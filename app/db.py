"""SQLite helpers.

Every call opens a short connection. WAL mode keeps reads fast while the
agent writes steps. A context variable lets the eval runner point at a
separate database file without touching the live one.
"""

from __future__ import annotations

import contextvars
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

from . import config

_SCHEMA_FILE = Path(__file__).with_name("schema.sql")
_db_override: contextvars.ContextVar[Path | None] = contextvars.ContextVar(
    "opsagent_db_path", default=None
)


def db_path() -> Path:
    return _db_override.get() or config.DB_PATH


@contextmanager
def database(path: Path | str):
    """Temporarily use another database file in this context."""
    token = _db_override.set(Path(path))
    try:
        yield Path(path)
    finally:
        _db_override.reset(token)


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    target = Path(path or db_path())
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init_db(path: Path | str | None = None) -> None:
    conn = connect(path)
    try:
        conn.executescript(_SCHEMA_FILE.read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()


def is_seeded(path: Path | str | None = None) -> bool:
    target = Path(path or db_path())
    if not target.exists():
        return False
    try:
        conn = connect(target)
        row = conn.execute("SELECT COUNT(*) AS n FROM ticket").fetchone()
        conn.close()
        return bool(row and row["n"])
    except sqlite3.Error:
        return False


@contextmanager
def session(path: Path | str | None = None):
    conn = connect(path)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def q(sql: str, params: Iterable[Any] = ()) -> list[dict]:
    conn = connect()
    try:
        return [dict(row) for row in conn.execute(sql, tuple(params)).fetchall()]
    finally:
        conn.close()


def q1(sql: str, params: Iterable[Any] = ()) -> dict | None:
    rows = q(sql, params)
    return rows[0] if rows else None


def execute(sql: str, params: Iterable[Any] = ()) -> int:
    conn = connect()
    try:
        cur = conn.execute(sql, tuple(params))
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def scalar(sql: str, params: Iterable[Any] = (), default: Any = None) -> Any:
    row = q1(sql, params)
    if not row:
        return default
    return next(iter(row.values()))
