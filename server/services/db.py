"""Shared SQLite connection helper with proper closing, WAL mode, and busy timeout."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


@contextmanager
def connect_db(db_path: Path | None, service_name: str = "Service") -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection, run inside a transaction, and always close it.

    Python's `with sqlite3.connect(...) as conn:` only commits/rolls back
    transactions without closing the underlying file descriptor. Wrapping it
    in try/finally guarantees no FD leaks and sets a busy timeout + WAL mode
    for concurrent FastAPI worker threads.
    """
    if db_path is None:
        raise RuntimeError(f"{service_name}.init() was not called")
    conn = sqlite3.connect(db_path, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        with conn:
            yield conn
    finally:
        conn.close()
