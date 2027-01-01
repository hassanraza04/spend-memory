"""Shared access rules for the local DuckDB file.

Requests in this process may read and write side by side. Work that needs the
file to itself, such as a dbt build in another process or deleting the file,
waits for open connections to close and holds back new ones.
"""

from __future__ import annotations

import fcntl
import json
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from threading import Condition, Lock, RLock

import duckdb


class _DatabaseGate:
    def __init__(self) -> None:
        self.write_lock = Lock()
        self.job_lock = RLock()
        self._changed = Condition()
        self._open_connections = 0
        self._exclusive = False

    @contextmanager
    def shared(self) -> Iterator[None]:
        with self._changed:
            self._changed.wait_for(lambda: not self._exclusive)
            self._open_connections += 1
        try:
            yield
        finally:
            with self._changed:
                self._open_connections -= 1
                self._changed.notify_all()

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        with self._changed:
            self._changed.wait_for(lambda: not self._exclusive)
            self._exclusive = True
            self._changed.wait_for(lambda: self._open_connections == 0)
        try:
            yield
        finally:
            with self._changed:
                self._exclusive = False
                self._changed.notify_all()


_GATES: dict[str, _DatabaseGate] = {}
_GATES_LOCK = Lock()


def _gate_for(database_path: Path) -> _DatabaseGate:
    key = str(Path(database_path).resolve())
    with _GATES_LOCK:
        gate = _GATES.get(key)
        if gate is None:
            gate = _DatabaseGate()
            _GATES[key] = gate
        return gate


@contextmanager
def open_database(
    database_path: Path, *, create: bool = False
) -> Iterator[duckdb.DuckDBPyConnection]:
    """Open a connection that can run alongside others in this process.

    DuckDB rejects mixing read-only and read-write connections to one file, so
    every connection uses the same mode. Do not nest calls in one thread.
    """
    with _gate_for(database_path).shared():
        if not create and not Path(database_path).exists():
            raise duckdb.CatalogException("local database does not exist")
        with duckdb.connect(str(database_path)) as connection:
            yield connection


@contextmanager
def database_write_lock(database_path: Path) -> Iterator[None]:
    """Serialize every DuckDB writer in this process and across local workers."""
    resolved_database_path = Path(database_path).resolve()
    resolved_database_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = resolved_database_path.with_name(
        f".{resolved_database_path.name}.write.lock"
    )
    with _gate_for(resolved_database_path).write_lock:
        lock_fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
            os.close(lock_fd)


@contextmanager
def exclusive_database(database_path: Path) -> Iterator[None]:
    """Hold the database file with no open connections in this process."""
    with database_write_lock(database_path), _gate_for(database_path).exclusive():
        yield


@contextmanager
def workspace_job(database_path: Path) -> Iterator[None]:
    """Run imports, refreshes, resets and deletion one at a time."""
    with _gate_for(database_path).job_lock:
        yield


def insert_rows(
    connection: duckdb.DuckDBPyConnection,
    table: str,
    columns: Sequence[str],
    rows: Sequence[Sequence[object]],
    on_conflict: str = "",
) -> None:
    """Insert many rows in one statement; DuckDB is slow at one insert per row."""
    if not rows:
        return
    values = ", ".join(f"row ->> {index}" for index in range(len(columns)))
    connection.execute(
        f"INSERT INTO {table} ({', '.join(columns)}) "
        f"SELECT {values} FROM (SELECT unnest(?::JSON[]) AS row) {on_conflict}",
        [json.dumps(rows, default=str)],
    )
