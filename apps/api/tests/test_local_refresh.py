from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Thread

import duckdb
import pytest
from app.main import create_app, prepare_workspace
from fastapi.testclient import TestClient
from spend_memory.api.dependencies import get_ingestion_service
from spend_memory.local_refresh import LocalWorkspaceRefresh
from spend_memory.storage.database import exclusive_database, open_database
from spend_memory.storage.repository import apply_migrations

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


def _count_builds(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    builds: list[Path] = []
    original = LocalWorkspaceRefresh._build_analytics

    def counted(self: LocalWorkspaceRefresh) -> None:
        builds.append(self.database_path)
        original(self)

    monkeypatch.setattr(LocalWorkspaceRefresh, "_build_analytics", counted)
    return builds


def test_analytics_are_built_once_then_follow_new_rows(tmp_path: Path, monkeypatch) -> None:
    builds = _count_builds(monkeypatch)
    client = TestClient(create_app(tmp_path / "spend-memory.duckdb", tmp_path / "data"))
    header = "transaction_id,posted_date,account_id,currency,amount_minor,description,transaction_type\n"

    for number in (1, 2):
        row = f"SYN-0000{number},2026-01-0{number},ACCOUNT-1,AED,-1200,Lunch {number},debit\n"
        response = client.post(
            "/api/v1/imports",
            files={"file": (f"{number}.csv", (header + row).encode(), "text/csv")},
        )
        assert response.status_code == 201

    assert len(builds) == 1
    with duckdb.connect(str(tmp_path / "spend-memory.duckdb"), read_only=True) as connection:
        assert connection.execute(
            "SELECT count(*) FROM analytics.mart_transactions"
        ).fetchone() == (2,)


def test_analytics_are_rebuilt_when_the_models_change(tmp_path: Path, monkeypatch) -> None:
    builds: list[Path] = []
    monkeypatch.setattr(
        LocalWorkspaceRefresh, "_build_analytics", lambda self: builds.append(self.database_path)
    )
    database_path = tmp_path / "spend-memory.duckdb"
    apply_migrations(database_path)
    refresh = LocalWorkspaceRefresh(database_path)

    refresh.prepare()
    refresh.prepare()
    assert len(builds) == 1

    monkeypatch.setattr(LocalWorkspaceRefresh, "_analytics_fingerprint", lambda self: "changed")
    refresh.prepare()
    assert len(builds) == 2


def test_reads_finish_while_an_import_is_running(tmp_path: Path) -> None:
    app = create_app(tmp_path / "spend-memory.duckdb", tmp_path / "data")
    client = TestClient(app)
    source = REPOSITORY_ROOT / "sample_data/source/aed_january_2026.csv"
    files = {"file": (source.name, source.read_bytes(), "text/csv")}
    assert client.post("/api/v1/imports", files=files).status_code == 201

    started, release = Event(), Event()

    class _SlowImports:
        def import_document(self, **_kwargs: object) -> None:
            started.set()
            release.wait(10)
            raise AssertionError("stop here")

    app.dependency_overrides[get_ingestion_service] = _SlowImports
    importer = Thread(
        target=lambda: TestClient(app, raise_server_exceptions=False).post(
            "/api/v1/imports", files=files
        )
    )
    importer.start()
    try:
        assert started.wait(5)
        response = client.get("/api/v1/transactions")
        assert not release.is_set()
        assert importer.is_alive()
        assert response.json()["total"] == 18
    finally:
        release.set()
        importer.join()


def test_exclusive_access_waits_for_open_connections(tmp_path: Path) -> None:
    database_path = tmp_path / "spend-memory.duckdb"
    apply_migrations(database_path)
    acquired = Event()

    def take_over() -> None:
        with exclusive_database(database_path):
            acquired.set()

    with open_database(database_path):
        worker = Thread(target=take_over)
        worker.start()
        assert not acquired.wait(0.1)
    worker.join(5)
    assert acquired.is_set()


def test_opening_a_deleted_workspace_does_not_recreate_it(tmp_path: Path) -> None:
    database_path = tmp_path / "spend-memory.duckdb"
    with pytest.raises(duckdb.CatalogException), open_database(database_path):
        pass
    assert not database_path.exists()


def test_parallel_reads_right_after_an_import_all_succeed(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "spend-memory.duckdb", tmp_path / "data"))
    source = REPOSITORY_ROOT / "sample_data/source/aed_january_2026.csv"
    paths = ["transactions", "transactions?limit=1", "lens", "unverified-statements"] * 2

    client.post("/api/v1/imports", files={"file": (source.name, source.read_bytes(), "text/csv")})
    with ThreadPoolExecutor(len(paths)) as pool:
        responses = list(pool.map(lambda path: client.get(f"/api/v1/{path}"), paths))

    assert [response.status_code for response in responses] == [200] * len(paths)


def test_startup_refreshes_activity_only_after_the_models_change(
    tmp_path: Path, monkeypatch
) -> None:
    built = iter((True, False))
    refreshed: list[Path] = []
    monkeypatch.setattr(LocalWorkspaceRefresh, "prepare", lambda self: next(built))
    monkeypatch.setattr(
        LocalWorkspaceRefresh, "refresh", lambda self: refreshed.append(self.database_path)
    )

    prepare_workspace(tmp_path / "spend-memory.duckdb")
    prepare_workspace(tmp_path / "spend-memory.duckdb")

    assert len(refreshed) == 1
