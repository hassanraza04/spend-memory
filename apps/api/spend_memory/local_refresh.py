from __future__ import annotations

import os
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from spend_memory.enrichment.repository import EnrichmentRepository
from spend_memory.enrichment.service import EnrichmentService
from spend_memory.storage.database import (
    database_write_lock,
    exclusive_database,
    open_database,
    workspace_job,
)
from spend_memory.storage.repository import apply_migrations

_MODEL_SOURCES = ("dbt_project.yml", "macros/**/*.sql", "models/**/*", "seeds/**/*")


class LocalRefreshError(Exception):
    pass


class LocalWorkspaceRefresh:
    def __init__(self, database_path: Path) -> None:
        self.database_path = Path(database_path)
        self.project_root = Path(__file__).resolve().parents[3]

    def refresh(self) -> None:
        """Update derived activity after stored rows or corrections change."""
        try:
            with workspace_job(self.database_path):
                self.prepare()
                EnrichmentService(EnrichmentRepository(self.database_path)).refresh()
        except Exception:  # noqa: BLE001
            raise LocalRefreshError from None

    def prepare(self) -> bool:
        """Create the analytics views, unless this version already exists.

        The models are views over the stored rows, so new imports show up in
        them without another dbt run. Returns whether the views were created.
        """
        with workspace_job(self.database_path):
            apply_migrations(self.database_path)
            fingerprint = self._analytics_fingerprint()
            if self._built_fingerprint() == fingerprint:
                return False
            with exclusive_database(self.database_path):
                self._build_analytics()
            self._record_fingerprint(fingerprint)
            return True

    def _analytics_fingerprint(self) -> str:
        analytics = self.project_root / "analytics"
        digest = sha256()
        for path in sorted({path for pattern in _MODEL_SOURCES for path in analytics.glob(pattern)}):
            if path.is_file():
                digest.update(str(path.relative_to(analytics)).encode())
                digest.update(path.read_bytes())
        return digest.hexdigest()

    def _built_fingerprint(self) -> str | None:
        try:
            with open_database(self.database_path) as connection:
                row = connection.execute("SELECT fingerprint FROM analytics.build_state").fetchone()
        except duckdb.CatalogException:
            return None
        return None if row is None else row[0]

    def _record_fingerprint(self, fingerprint: str) -> None:
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            connection.execute("CREATE SCHEMA IF NOT EXISTS analytics")
            connection.execute(
                "CREATE OR REPLACE TABLE analytics.build_state AS SELECT ?::VARCHAR AS fingerprint",
                [fingerprint],
            )

    def _build_analytics(self) -> None:
        # Data tests run in the test suite. Here they would only slow the build.
        with TemporaryDirectory() as scratch:
            subprocess.run(
                [
                    sys.executable, "-m", "dbt.cli.main", "build",
                    "--project-dir", "analytics", "--profiles-dir", "analytics",
                    "--target-path", f"{scratch}/target", "--log-path", f"{scratch}/logs",
                    "--exclude-resource-type", "test",
                ],
                check=True,
                cwd=self.project_root,
                env={**os.environ, "SPEND_MEMORY_DUCKDB_PATH": str(self.database_path.resolve())},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
