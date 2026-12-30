"""Strict read-only SQLite helpers for the web workspace.

Rules
-----
* ``immutable=1`` is used only when the WAL file is absent or empty (no
  unmerged WAL data to read, so SQLite must not create/modify -shm/-wal).
* When the WAL file is non-empty the connection uses ``mode=ro`` **without**
  ``immutable=1`` so committed WAL frames are visible (a stale main file must
  never be read).  A read transaction gives a consistent snapshot and does not
  block a concurrent writer (WAL mode).
* No function in this module ever executes a write statement.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any


def read_only_uri(path: Path | str) -> str:
    """Return a read-only SQLite URI honouring unmerged WAL files.

    Mirrors :func:`quantlab.paper.db.read_only_uri`: immutable only when WAL is
    absent/empty.  A non-empty WAL keeps plain ``mode=ro`` so committed rows in
    the WAL are visible.
    """
    p = Path(path)
    wal = Path(str(p) + "-wal")
    try:
        wal_empty = (not wal.exists()) or wal.stat().st_size == 0
    except OSError:
        wal_empty = True
    return f"file:{p}?mode=ro" + ("&immutable=1" if wal_empty else "")


def connect_ro(path: Path | str, *, timeout: float = 30.0) -> sqlite3.Connection:
    """Open a read-only connection with Row factory and busy timeout."""
    con = sqlite3.connect(read_only_uri(path), uri=True, timeout=timeout)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA query_only=ON")
        con.execute(f"PRAGMA busy_timeout={int(timeout * 1000)}")
    except sqlite3.Error:
        pass
    return con


@contextmanager
def ro_connection(path: Path | str, *, snapshot: bool = False, timeout: float = 30.0) -> Iterator[sqlite3.Connection]:
    """Context manager for a read-only connection.

    ``snapshot=True`` opens a deferred read transaction so multiple SELECTs see
    one consistent WAL snapshot (does not block writers).
    """
    con = connect_ro(path, timeout=timeout)
    try:
        if snapshot:
            con.execute("BEGIN")
        yield con
    finally:
        try:
            if snapshot:
                con.rollback()
        except sqlite3.Error:
            pass
        con.close()


def table_exists(con: sqlite3.Connection, table: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def rows(con: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    return [dict(r) for r in con.execute(sql, params).fetchall()]


def table_columns(con: sqlite3.Connection, table: str) -> list[str]:
    return [str(r[1]) for r in con.execute(f"PRAGMA table_info({table})").fetchall()]
