"""Shared SQLite connection policy for APEX runtime modules."""

from __future__ import annotations

import os
import sqlite3
import threading
import contextvars
from collections.abc import Set
from contextlib import closing, contextmanager
from pathlib import Path


_RUNTIME_CONFIG_LOCK = threading.Lock()
_RUNTIME_CONFIGURED_PATHS: set[str] = set()
_READ_SNAPSHOT: contextvars.ContextVar[tuple[str, _BorrowedConnection] | None] = contextvars.ContextVar(
    'stella_read_snapshot', default=None
)


def quote_identifier(name: str, *, allowed: Set[str] | None = None) -> str:
    """Quote one SQLite identifier. Omit allowed only for trusted schema names.

    Use a per-operation allowlist for selectable names and bind values with ?.
    """
    if allowed is not None and name not in allowed:
        raise ValueError("未允许的数据库表名或列名")
    return '"' + name.replace('"', '""') + '"'


class _RequestConnection(sqlite3.Connection):
    _scope_depth = 0

    def __enter__(self):
        super().__enter__()
        self._scope_depth += 1
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self._scope_depth -= 1
            if not self._scope_depth:
                self.close()


class _BorrowedConnection:
    def __init__(self, connection): self.connection = connection
    def __getattr__(self, name): return getattr(self.connection, name)
    def __enter__(self): return self
    def __exit__(self, *args): return False
    def close(self): pass
    def commit(self): pass
    def rollback(self): pass


def snapshot_active():
    return _READ_SNAPSHOT.get() is not None


@contextmanager
def read_snapshot(get_db):
    with closing(get_db()) as connection:
        path = connection.execute('PRAGMA database_list').fetchone()[2]
        connection.execute('PRAGMA query_only=ON')
        connection.execute('BEGIN')
        token = _READ_SNAPSHOT.set((str(Path(path).resolve()), _BorrowedConnection(connection)))
        try:
            yield
        finally:
            _READ_SNAPSHOT.reset(token)
            connection.rollback()


def connect_database(path: str | os.PathLike[str], *, close_on_exit: bool = False) -> sqlite3.Connection | _BorrowedConnection:
    """Open one short-lived application connection with consistent safety.

    Request factories opt in to closing the connection after its transaction
    context. Callers holding a connection explicitly may close it themselves.
    """
    resolved = Path(path).expanduser().resolve()
    snapshot = _READ_SNAPSHOT.get()
    if snapshot is not None and snapshot[0] == str(resolved):
        return snapshot[1]
    factory = _RequestConnection if close_on_exit else sqlite3.Connection
    connection = sqlite3.connect(str(resolved), factory=factory)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        wal_enabled = os.environ.get("LEGAL_KB_SQLITE_WAL", "1").strip().lower() not in {
            "0", "false", "no", "off"
        }
        if wal_enabled:
            with _RUNTIME_CONFIG_LOCK:
                key = str(resolved)
                if key not in _RUNTIME_CONFIGURED_PATHS:
                    connection.execute("PRAGMA journal_mode = WAL")
                    connection.execute("PRAGMA synchronous = NORMAL")
                    _RUNTIME_CONFIGURED_PATHS.add(key)
    except BaseException:
        connection.close()
        raise
    return connection


def reset_runtime_configuration_for_tests() -> None:
    """Clear process-local negotiation state; never changes database data."""
    with _RUNTIME_CONFIG_LOCK:
        _RUNTIME_CONFIGURED_PATHS.clear()
