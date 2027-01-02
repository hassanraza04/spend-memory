from __future__ import annotations

import fcntl
import multiprocessing
import os
import signal
import stat
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4
from weakref import WeakValueDictionary

import duckdb
import fitz

from spend_memory.ingestion.base import ParsedRawTransaction
from spend_memory.ingestion.delimited import decode_text
from spend_memory.ingestion.resource_limits import (
    ResourceLimits,
    apply_resource_limits,
)
from spend_memory.storage.database import (
    database_write_lock,
    insert_rows,
    open_database,
)


@dataclass(frozen=True)
class ImportResult:
    document_id: UUID
    run_id: UUID
    transaction_count: int
    was_already_imported: bool
    parser_id: str
    parser_version: str


@dataclass(frozen=True)
class ImportInspection:
    document_id: UUID
    run_id: UUID
    original_filename: str
    mime_type: str
    byte_size: int
    transaction_count: int
    parser_id: str
    parser_version: str
    is_demo: bool


@dataclass(frozen=True)
class ImportLimits:
    max_document_bytes: int = 20 * 1024 * 1024
    max_pdf_pages: int = 100
    max_pdf_objects: int = 50_000
    max_pdf_page_width_points: float = 14_400
    max_pdf_page_height_points: float = 14_400
    pdf_preflight_timeout_seconds: float = 5.0
    # Long enough to read a scanned statement of several dozen pages. The web
    # proxy has to wait longer than this: see proxyTimeout in next.config.ts.
    parser_timeout_seconds: float = 180.0
    max_parsed_transactions: int = 10_000
    parser_cpu_limit_seconds: int = 180
    parser_address_space_bytes: int = 1_500 * 1024 * 1024
    parser_max_open_files: int = 64

    def pdf_preflight_resource_limits(self) -> ResourceLimits:
        """Use the same worker budget for structural PDF inspection."""
        return ResourceLimits(
            cpu_seconds=self.parser_cpu_limit_seconds,
            address_space_bytes=self.parser_address_space_bytes,
            max_open_files=self.parser_max_open_files,
        )


# Each table of corrections to a row, with the columns to copy and their values.
_CORRECTIONS = {
    "transaction_reviews": {
        "decision": "correction.decision",
        "decided_at": "correction.decided_at",
    },
    "transaction_category_overrides": {
        "category_id": "correction.category_id",
        "confirmed_at": "correction.confirmed_at",
    },
    "transaction_counterparty_assignments": {
        "transaction_counterparty_assignment_id": "uuid()",
        "counterparty_id": "correction.counterparty_id",
        "confirmed_at": "correction.confirmed_at",
    },
    "transaction_insight_states": {
        "state": "correction.state",
        "reason": "correction.reason",
        "updated_at": "correction.updated_at",
    },
}
_RAW_FIELDS = (
    "date_text",
    "description_text",
    "amount_text",
    "normalized_amount_text",
    "normalized_date_text",
    "currency_text",
    "source_page",
    "source_row",
    "source_text",
    "extraction_method",
    "raw_account_identity",
    "raw_account_reference",
    "raw_balance_text",
    "extraction_confidence",
)

# Parsers that were removed, whose stored imports are kept as they are.
_RETIRED_PARSER_IDS = frozenset({"ubl-account-statement-pdf"})

DEFAULT_IMPORT_LIMITS = ImportLimits()
_IMPORT_GATES = WeakValueDictionary()
_IMPORT_GATES_LOCK = Lock()


@contextmanager
def _import_gate(key: tuple[str, str, str]) -> Iterator[None]:
    with _IMPORT_GATES_LOCK:
        gate = _IMPORT_GATES.get(key)
        if gate is None:
            gate = Lock()
            _IMPORT_GATES[key] = gate
    with gate:
        yield


@contextmanager
def _document_file_lock(
    data_directory: Path,
    document_sha256: str,
) -> Iterator[None]:
    data_directory.mkdir(parents=True, exist_ok=True)
    locks_directory = data_directory / ".locks"
    lock_path = locks_directory / f"{document_sha256}.lock"
    directory_fd = os.open(data_directory, os.O_RDONLY)
    document_lock_fd: int | None = None

    try:
        while document_lock_fd is None:
            fcntl.flock(directory_fd, fcntl.LOCK_EX)
            candidate_fd: int | None = None
            try:
                locks_directory.mkdir(mode=0o700, exist_ok=True)
                candidate_fd = os.open(
                    lock_path,
                    os.O_RDWR | os.O_CREAT,
                    0o600,
                )
                try:
                    fcntl.flock(
                        candidate_fd,
                        fcntl.LOCK_EX | fcntl.LOCK_NB,
                    )
                except BlockingIOError:
                    os.close(candidate_fd)
                else:
                    document_lock_fd = candidate_fd
            finally:
                fcntl.flock(directory_fd, fcntl.LOCK_UN)

            if document_lock_fd is None:
                time.sleep(0.01)

        yield
    finally:
        if document_lock_fd is not None:
            fcntl.flock(directory_fd, fcntl.LOCK_EX)
            try:
                try:
                    artifact_stat = lock_path.stat(follow_symlinks=False)
                except FileNotFoundError:
                    pass
                else:
                    lock_stat = os.fstat(document_lock_fd)
                    if (
                        artifact_stat.st_dev == lock_stat.st_dev
                        and artifact_stat.st_ino == lock_stat.st_ino
                    ):
                        lock_path.unlink()

                fcntl.flock(document_lock_fd, fcntl.LOCK_UN)
                os.close(document_lock_fd)
                document_lock_fd = None
                try:
                    locks_directory.rmdir()
                except OSError:
                    pass
            finally:
                if document_lock_fd is not None:
                    fcntl.flock(document_lock_fd, fcntl.LOCK_UN)
                    os.close(document_lock_fd)
                fcntl.flock(directory_fd, fcntl.LOCK_UN)
        os.close(directory_fd)


class ImportRepositoryError(Exception):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def apply_migrations(
    database_path: Path,
    *,
    migration_directory: Path | None = None,
) -> None:
    """Apply each bundled migration once in one transaction."""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    storage_directory = Path(__file__).parent
    migration_directory = migration_directory or storage_directory / "migrations"
    migration_paths = sorted(migration_directory.glob("*.sql"))
    if {path.stem for path in migration_paths} <= _applied_migrations(database_path):
        return

    with (
        database_write_lock(database_path),
        open_database(database_path, create=True) as connection,
    ):
        connection.execute("BEGIN TRANSACTION")
        try:
            connection.execute(
                (storage_directory / "schema.sql").read_text(encoding="utf-8")
            )
            applied = {
                row[0]
                for row in connection.execute(
                    "SELECT version FROM storage_migrations"
                ).fetchall()
            }
            for migration_path in migration_paths:
                if migration_path.stem in applied:
                    continue
                connection.execute(migration_path.read_text(encoding="utf-8"))
                connection.execute(
                    "INSERT INTO storage_migrations (version) VALUES (?)",
                    [migration_path.stem],
                )
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise


def _applied_migrations(database_path: Path) -> set[str]:
    try:
        with open_database(database_path) as connection:
            rows = connection.execute("SELECT version FROM storage_migrations").fetchall()
    except duckdb.CatalogException:
        return set()
    return {version for (version,) in rows}


class ImportRepository:
    def __init__(
        self,
        *,
        database_path: Path,
        data_directory: Path,
        limits: ImportLimits = DEFAULT_IMPORT_LIMITS,
    ) -> None:
        self.database_path = Path(database_path)
        self.data_directory = Path(data_directory)
        self.limits = limits
        apply_migrations(self.database_path)

    def store_preparsed_document(
        self,
        *,
        document: bytes,
        filename: str,
        declared_mime_type: str,
        parser_id: str,
        parser_version: str,
        transactions: list[ParsedRawTransaction],
    ) -> ImportResult:
        """Persist typed output that a safe ingress worker has already parsed.

        This method never selects or invokes a statement parser. Production
        callers must validate statement bytes and create ``transactions`` via
        ``IngestionService.import_document``'s isolated parser worker first.
        """
        if (
            not parser_id
            or not parser_version
            or not all(isinstance(transaction, ParsedRawTransaction) for transaction in transactions)
        ):
            raise ImportRepositoryError("invalid_parser_output")
        return self._store_prevalidated_document(
            document=document,
            filename=filename,
            declared_mime_type=declared_mime_type,
            parser_id=parser_id,
            parser_version=parser_version,
            transactions=transactions,
        )

    def find_existing_import(
        self,
        *,
        document: bytes,
        filename: str,
        declared_mime_type: str,
        parser_id: str,
        parser_version: str,
    ) -> ImportResult | None:
        """Return an exact successful run without invoking a parser.

        The caller supplies the parser identity because determining it from
        untrusted statement bytes would require parser detection. An existing
        result also verifies or repairs its private source file before it is
        returned.
        """
        if not parser_id or not parser_version:
            raise ImportRepositoryError("invalid_parser_identity")

        document_sha256 = sha256(document).hexdigest()
        final_path = self.data_directory / (
            f"{document_sha256}{_extension_for(declared_mime_type)}"
        )
        import_key = (
            str(self.database_path.resolve()),
            str(self.data_directory.resolve()),
            document_sha256,
        )
        with (
            _import_gate(import_key),
            _document_file_lock(self.data_directory.resolve(), document_sha256),
        ):
            return self._reuse_existing_run(
                document=document,
                filename=filename,
                declared_mime_type=declared_mime_type,
                parser_id=parser_id,
                parser_version=parser_version,
                document_sha256=document_sha256,
                final_path=final_path,
            )

    def find_retired_parser_import(
        self, *, document: bytes, filename: str, declared_mime_type: str
    ) -> ImportResult | None:
        """Return the active run of a parser that no longer exists.

        Reading the file again would give its rows new ids and drop the
        corrections the user made to the stored ones.
        """
        with open_database(self.database_path) as connection:
            run = connection.execute(
                """
                SELECT r.parser_id, r.parser_version
                FROM source_documents d
                JOIN import_runs r ON r.document_id = d.document_id AND r.is_active
                WHERE d.sha256_hex = ?
                """,
                [sha256(document).hexdigest()],
            ).fetchone()
        if run is None or run[0] not in _RETIRED_PARSER_IDS:
            return None
        return self.find_existing_import(
            document=document,
            filename=filename,
            declared_mime_type=declared_mime_type,
            parser_id=run[0],
            parser_version=run[1],
        )

    def record_isolated_parse_error(
        self,
        *,
        document: bytes,
        filename: str,
        declared_mime_type: str,
        parser_id: str | None,
        parser_version: str | None,
        code: str,
    ) -> None:
        """Record a safe error returned by the isolated parser worker."""
        self._record_error(
            document_sha256=sha256(document).hexdigest(),
            filename=filename,
            declared_mime_type=declared_mime_type,
            parser_id=parser_id,
            parser_version=parser_version,
            code=code,
        )

    def _store_prevalidated_document(
        self,
        *,
        document: bytes,
        filename: str,
        declared_mime_type: str,
        parser_id: str,
        parser_version: str,
        transactions: list[ParsedRawTransaction],
    ) -> ImportResult:
        document_sha256 = sha256(document).hexdigest()
        storage_filename = f"{document_sha256}{_extension_for(declared_mime_type)}"
        final_path = self.data_directory / storage_filename
        import_key = (
            str(self.database_path.resolve()),
            str(self.data_directory.resolve()),
            document_sha256,
        )

        with (
            _import_gate(import_key),
            _document_file_lock(self.data_directory.resolve(), document_sha256),
        ):
            return self._import_validated_document(
                document=document,
                filename=filename,
                declared_mime_type=declared_mime_type,
                parser_id=parser_id,
                parser_version=parser_version,
                transactions=transactions,
                document_sha256=document_sha256,
                storage_filename=storage_filename,
                final_path=final_path,
            )

    def validate_document(
        self,
        *,
        document: bytes,
        filename: str,
        declared_mime_type: str,
        password: str | None = None,
    ) -> None:
        """Reject unsafe input before any parser detection or parsing work."""
        if (
            not filename
            or filename in {".", ".."}
            or "/" in filename
            or "\\" in filename
            or "\0" in filename
        ):
            raise ImportRepositoryError("unsafe_filename")
        if len(document) > self.limits.max_document_bytes:
            raise ImportRepositoryError("document_too_large")
        if declared_mime_type not in {"application/pdf", "text/csv"}:
            raise ImportRepositoryError("unsupported_mime_type")
        if declared_mime_type == "text/csv" and (
            document.startswith(b"%PDF-") or not _is_text_document(document)
        ):
            raise ImportRepositoryError("mime_type_mismatch")
        if declared_mime_type == "application/pdf" and not document.startswith(
            b"%PDF-"
        ):
            raise ImportRepositoryError("mime_type_mismatch")
        if declared_mime_type == "application/pdf":
            self._validate_pdf(document, password)

    def mark_document_as_demo(self, document_id: UUID) -> None:
        """Mark a synthetic document after it passes the normal safe ingress."""
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            connection.execute(
                "UPDATE source_documents SET is_demo = true WHERE document_id = ?",
                [document_id],
            )

    def inspect_document(self, document_id: UUID) -> ImportInspection | None:
        with open_database(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT documents.document_id, runs.run_id, documents.original_filename,
                    documents.mime_type, documents.byte_size,
                    (SELECT count(*) FROM raw_transactions WHERE import_run_id = runs.run_id),
                    runs.parser_id, runs.parser_version, coalesce(documents.is_demo, false)
                FROM source_documents AS documents
                JOIN import_runs AS runs
                  ON runs.document_id = documents.document_id AND runs.is_active
                WHERE documents.document_id = ?
                """,
                [document_id],
            ).fetchone()
        return None if row is None else ImportInspection(*row)

    def read_document_for_reprocess(
        self, document_id: UUID
    ) -> tuple[bytes, str, str] | None:
        with open_database(self.database_path) as connection:
            row = connection.execute(
                """
                SELECT storage_filename, sha256_hex, original_filename, mime_type
                FROM source_documents WHERE document_id = ?
                """,
                [document_id],
            ).fetchone()
        if row is None:
            return None
        storage_filename, document_sha256, filename, mime_type = row
        path = self.data_directory / storage_filename
        if Path(storage_filename).name != storage_filename:
            raise ImportRepositoryError("storage_failed")
        try:
            document = path.read_bytes()
        except OSError:
            raise ImportRepositoryError("storage_failed") from None
        if sha256(document).hexdigest() != document_sha256:
            raise ImportRepositoryError("storage_failed")
        return document, filename, mime_type

    def _reuse_existing_run(
        self,
        *,
        document: bytes,
        filename: str,
        declared_mime_type: str,
        parser_id: str,
        parser_version: str,
        document_sha256: str,
        final_path: Path,
    ) -> ImportResult | None:
        """Return an exact stored run, and make it the document's active one."""
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            existing = connection.execute(
                """
                SELECT d.document_id, r.run_id, r.is_active,
                       (SELECT count(*)
                        FROM raw_transactions t
                        WHERE t.import_run_id = r.run_id)
                FROM source_documents d
                JOIN import_runs r ON r.document_id = d.document_id
                WHERE d.sha256_hex = ?
                  AND r.parser_id = ?
                  AND r.parser_version = ?
                """,
                [document_sha256, parser_id, parser_version],
            ).fetchone()
        if existing is None:
            return None
        document_id, run_id, is_active, transaction_count = existing
        try:
            self._ensure_document_file(
                document=document,
                document_sha256=document_sha256,
                final_path=final_path,
            )
            if not is_active:
                self._activate_run(document_id, run_id)
        except Exception:  # noqa: BLE001
            self._record_error(
                document_sha256=document_sha256,
                filename=filename,
                declared_mime_type=declared_mime_type,
                parser_id=parser_id,
                parser_version=parser_version,
                code="storage_failed",
            )
            raise ImportRepositoryError("storage_failed") from None
        return ImportResult(
            document_id=document_id,
            run_id=run_id,
            transaction_count=transaction_count,
            was_already_imported=True,
            parser_id=parser_id,
            parser_version=parser_version,
        )

    def _activate_run(self, document_id: UUID, run_id: UUID) -> None:
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            # One statement, so the document always has exactly one active run.
            connection.execute(
                "UPDATE import_runs SET is_active = (run_id = ?) WHERE document_id = ?",
                [run_id, document_id],
            )

    def _import_validated_document(
        self,
        *,
        document: bytes,
        filename: str,
        declared_mime_type: str,
        parser_id: str,
        parser_version: str,
        transactions: list[ParsedRawTransaction],
        document_sha256: str,
        storage_filename: str,
        final_path: Path,
    ) -> ImportResult:
        existing = self._reuse_existing_run(
            document=document,
            filename=filename,
            declared_mime_type=declared_mime_type,
            parser_id=parser_id,
            parser_version=parser_version,
            document_sha256=document_sha256,
            final_path=final_path,
        )
        if existing is not None:
            return existing

        document_id = uuid4()
        run_id = uuid4()
        try:
            staged_path = self._stage_document(document, document_sha256)
        except Exception:  # noqa: BLE001
            self._record_error(
                document_sha256=document_sha256,
                filename=filename,
                declared_mime_type=declared_mime_type,
                parser_id=parser_id,
                parser_version=parser_version,
                code="storage_failed",
            )
            raise ImportRepositoryError("storage_failed") from None
        remove_final_file_on_failure = False

        try:
            with (
                database_write_lock(self.database_path),
                open_database(self.database_path) as connection,
            ):
                connection.execute("BEGIN TRANSACTION")
                try:
                    existing_document = connection.execute(
                        """
                        SELECT document_id
                        FROM source_documents
                        WHERE sha256_hex = ?
                        """,
                        [document_sha256],
                    ).fetchone()
                    if existing_document is None:
                        connection.execute(
                            """
                            INSERT INTO source_documents (
                                document_id,
                                sha256_hex,
                                original_filename,
                                mime_type,
                                byte_size,
                                storage_filename
                            )
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            [
                                document_id,
                                document_sha256,
                                filename,
                                declared_mime_type,
                                len(document),
                                storage_filename,
                            ],
                        )
                    else:
                        document_id = existing_document[0]

                    previous_run = connection.execute(
                        "SELECT run_id FROM import_runs WHERE document_id = ? AND is_active",
                        [document_id],
                    ).fetchone()
                    connection.execute(
                        """
                        INSERT INTO import_runs (
                            run_id,
                            document_id,
                            parser_id,
                            parser_version,
                            is_active
                        )
                        VALUES (?, ?, ?, ?, true)
                        """,
                        [
                            run_id,
                            document_id,
                            parser_id,
                            parser_version,
                        ],
                    )
                    connection.execute(
                        """
                        UPDATE import_runs
                        SET is_active = false
                        WHERE document_id = ? AND run_id <> ?
                        """,
                        [document_id, run_id],
                    )
                    insert_rows(
                        connection,
                        "raw_transactions",
                        ("raw_transaction_id", "import_run_id", "source_ordinal", *_RAW_FIELDS),
                        [
                            [
                                uuid4(),
                                run_id,
                                source_ordinal,
                                *(getattr(transaction, field) for field in _RAW_FIELDS),
                            ]
                            for source_ordinal, transaction in enumerate(transactions, start=1)
                        ],
                    )
                    if previous_run is not None:
                        _keep_corrections(connection, previous_run[0], run_id)

                    if not _file_has_sha256(final_path, document_sha256):
                        remove_final_file_on_failure = existing_document is None
                        os.replace(staged_path, final_path)
                        _fsync_directory(self.data_directory)
                    connection.execute("COMMIT")
                except BaseException:
                    connection.execute("ROLLBACK")
                    raise
        except BaseException as error:
            if remove_final_file_on_failure:
                final_path.unlink(missing_ok=True)
                _fsync_directory(self.data_directory)
            if not isinstance(error, Exception):
                raise
            self._record_error(
                document_sha256=document_sha256,
                filename=filename,
                declared_mime_type=declared_mime_type,
                parser_id=parser_id,
                parser_version=parser_version,
                code="storage_failed",
            )
            raise ImportRepositoryError("storage_failed") from None
        finally:
            staged_path.unlink(missing_ok=True)

        return ImportResult(
            document_id=document_id,
            run_id=run_id,
            transaction_count=len(transactions),
            was_already_imported=False,
            parser_id=parser_id,
            parser_version=parser_version,
        )

    def _stage_document(self, document: bytes, document_sha256: str) -> Path:
        self.data_directory.mkdir(parents=True, exist_ok=True)
        staged_path = self.data_directory / f".{document_sha256}.{uuid4().hex}.tmp"
        try:
            with staged_path.open("xb") as staged_file:
                staged_path.chmod(0o600)
                staged_file.write(document)
                staged_file.flush()
                os.fsync(staged_file.fileno())
        except BaseException:
            staged_path.unlink(missing_ok=True)
            raise
        return staged_path

    def _ensure_document_file(
        self,
        *,
        document: bytes,
        document_sha256: str,
        final_path: Path,
    ) -> None:
        if _file_has_sha256(final_path, document_sha256):
            return
        staged_path = self._stage_document(document, document_sha256)
        try:
            os.replace(staged_path, final_path)
            _fsync_directory(self.data_directory)
        finally:
            staged_path.unlink(missing_ok=True)

    def _record_error(
        self,
        *,
        document_sha256: str,
        filename: str,
        declared_mime_type: str,
        parser_id: str | None,
        parser_version: str | None,
        code: str,
    ) -> None:
        with (
            database_write_lock(self.database_path),
            open_database(self.database_path) as connection,
        ):
            connection.execute(
                """
                INSERT INTO import_errors (
                    error_id,
                    document_sha256_hex,
                    original_filename,
                    declared_mime_type,
                    parser_id,
                    parser_version,
                    error_type,
                    error_message
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    uuid4(),
                    document_sha256,
                    filename,
                    declared_mime_type,
                    parser_id,
                    parser_version,
                    code,
                    code,
                ],
            )

    def _validate_pdf(self, document: bytes, password: str | None = None) -> None:
        timeout_seconds = self.limits.pdf_preflight_timeout_seconds
        if timeout_seconds <= 0:
            raise ImportRepositoryError("pdf_preflight_timeout")
        deadline = time.monotonic() + timeout_seconds
        work_deadline = _pdf_preflight_work_deadline(deadline, timeout_seconds)

        process_context = multiprocessing.get_context("spawn")
        receive_result, send_result = process_context.Pipe(duplex=False)
        worker_args = (
            (document, self.limits, send_result)
            if password is None
            else (document, password, self.limits, send_result)
        )
        worker = process_context.Process(
            target=_pdf_preflight_worker,
            args=worker_args,
        )
        try:
            worker.start()
            send_result.close()
            _join_preflight_worker_until_deadline(worker, work_deadline)
            if worker.is_alive():
                _stop_preflight_worker_until_deadline(worker, deadline)
                raise ImportRepositoryError("pdf_preflight_timeout")
            if worker.exitcode != 0 or not receive_result.poll():
                raise ImportRepositoryError(_pdf_preflight_exit_error(worker))
            error_code = receive_result.recv()
        finally:
            send_result.close()
            receive_result.close()
            if worker.is_alive():
                _stop_preflight_worker_until_deadline(worker, deadline)
            if not worker.is_alive():
                worker.close()

        if error_code is not None:
            raise ImportRepositoryError(error_code)


def _keep_corrections(
    connection: duckdb.DuckDBPyConnection, previous_run_id: UUID, run_id: UUID
) -> None:
    """Copy what a person decided about a row to the same row of a newer reading.

    A row is the same when its page, printed text, date, amount and currency are. Repeated rows
    are matched in the order they are printed.
    """
    for table, columns in _CORRECTIONS.items():
        connection.execute(
            f"""
            INSERT INTO {table} (raw_transaction_id, {", ".join(columns)})
            WITH numbered AS (
                SELECT raw_transaction_id, import_run_id, source_page, source_text, currency_text,
                    coalesce(normalized_date_text, date_text) AS posted,
                    coalesce(normalized_amount_text, amount_text) AS amount,
                    row_number() OVER (
                        PARTITION BY import_run_id, source_page, source_text, currency_text,
                            posted, amount
                        ORDER BY source_ordinal
                    ) AS occurrence
                FROM raw_transactions
                WHERE import_run_id IN (?, ?)
            )
            SELECT reread.raw_transaction_id, {", ".join(columns.values())}
            FROM {table} AS correction
            JOIN numbered AS earlier USING (raw_transaction_id)
            JOIN numbered AS reread
                ON reread.source_page IS NOT DISTINCT FROM earlier.source_page
                AND reread.source_text IS NOT DISTINCT FROM earlier.source_text
                AND reread.currency_text IS NOT DISTINCT FROM earlier.currency_text
                AND reread.posted = earlier.posted
                AND reread.amount = earlier.amount
                AND reread.occurrence = earlier.occurrence
            WHERE earlier.import_run_id = ? AND reread.import_run_id = ?
            """,
            [previous_run_id, run_id, previous_run_id, run_id],
        )


def holds_only_demo_data(database_path: Path) -> bool:
    """Return whether the workspace has documents and all of them are synthetic."""
    try:
        with open_database(database_path) as connection:
            return connection.execute(
                "SELECT coalesce(bool_and(coalesce(is_demo, false)), false) FROM source_documents"
            ).fetchone()[0]
    except duckdb.CatalogException:
        return False


def _extension_for(mime_type: str) -> str:
    return {
        "application/pdf": ".pdf",
        "text/csv": ".csv",
    }[mime_type]


def _is_text_document(document: bytes) -> bool:
    return decode_text(document) is not None


def _file_has_sha256(path: Path, expected_sha256: str) -> bool:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        file_fd = os.open(path, flags)
    except OSError:
        return False
    try:
        if not stat.S_ISREG(os.fstat(file_fd).st_mode):
            return False
        digest = sha256()
        while chunk := os.read(file_fd, 1024 * 1024):
            digest.update(chunk)
        return digest.hexdigest() == expected_sha256
    except OSError:
        return False
    finally:
        os.close(file_fd)


def _fsync_directory(directory: Path) -> None:
    directory_fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def _pdf_preflight_worker(
    document: bytes,
    password_or_limits: str | ImportLimits | None,
    limits_or_connection: ImportLimits | object,
    result_connection=None,
) -> None:
    if result_connection is None:
        password = None
        limits = password_or_limits
        result_connection = limits_or_connection
    else:
        password = password_or_limits
        limits = limits_or_connection
    assert isinstance(limits, ImportLimits)
    error_code: str | None = None
    try:
        apply_resource_limits(limits.pdf_preflight_resource_limits())
        with fitz.open(stream=document, filetype="pdf") as pdf:
            if pdf.needs_pass:
                if not password:
                    error_code = "password_required"
                elif not pdf.authenticate(password):
                    error_code = "invalid_password"
            if error_code is None and not pdf.page_count:
                error_code = "invalid_pdf"
            elif error_code is None and pdf.page_count > limits.max_pdf_pages:
                error_code = "pdf_page_limit"
            elif error_code is None and pdf.xref_length() > limits.max_pdf_objects:
                error_code = "pdf_object_limit"
            elif error_code is None:
                for page in pdf:
                    if (
                        page.rect.width > limits.max_pdf_page_width_points
                        or page.rect.height > limits.max_pdf_page_height_points
                    ):
                        error_code = "pdf_page_dimensions"
                        break
    except MemoryError:
        error_code = "resource_limit"
    except (fitz.FileDataError, RuntimeError, ValueError):
        error_code = "invalid_pdf"
    try:
        result_connection.send(error_code)
    finally:
        result_connection.close()


def _pdf_preflight_exit_error(worker) -> str:
    resource_signals = {
        -signal_number
        for signal_number in (
            getattr(signal, "SIGXCPU", None),
            getattr(signal, "SIGKILL", None),
        )
        if signal_number is not None
    }
    if worker.exitcode in resource_signals:
        return "resource_limit"
    return "invalid_pdf"


def _join_preflight_worker_until_deadline(worker, deadline: float) -> None:
    worker.join(timeout=max(0, deadline - time.monotonic()))


def _stop_preflight_worker_until_deadline(worker, deadline: float) -> None:
    if worker.is_alive():
        worker.terminate()
    if worker.is_alive():
        remaining_seconds = max(0, deadline - time.monotonic())
        terminate_deadline = min(
            deadline,
            time.monotonic() + min(0.1, remaining_seconds / 2),
        )
        _join_preflight_worker_until_deadline(worker, terminate_deadline)
    if worker.is_alive():
        worker.kill()
    if worker.is_alive():
        _join_preflight_worker_until_deadline(worker, deadline)


def _pdf_preflight_work_deadline(deadline: float, timeout_seconds: float) -> float:
    cleanup_reserve_seconds = min(0.25, max(0, timeout_seconds * 0.2))
    return deadline - cleanup_reserve_seconds
