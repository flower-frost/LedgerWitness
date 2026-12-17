"""One read path for user SQL, offline plans and verifiable reports."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ledgerwitness.models import QueryResult
from ledgerwitness.query.validate import validate_sql

from .database import database

_FUNCTIONS = frozenset(
    [
        "abs",
        "avg",
        "count",
        "coalesce",
        "date",
        "datetime",
        "dense_rank",
        "first_value",
        "glob",
        "group_concat",
        "hex",
        "ifnull",
        "iif",
        "instr",
        "julianday",
        "lag",
        "last_value",
        "lead",
        "length",
        "like",
        "lower",
        "ltrim",
        "max",
        "min",
        "nullif",
        "printf",
        "quote",
        "rank",
        "replace",
        "round",
        "row_number",
        "rtrim",
        "sign",
        "strftime",
        "substr",
        "substring",
        "sum",
        "time",
        "total",
        "trim",
        "typeof",
        "unicode",
        "unixepoch",
        "upper",
    ]
)
_TABLES = frozenset(
    {"transactions", "import_batches", "audit_runs", "refund_matches", "ledger", "sqlite_master"}
)
MAX_ROWS = 100_000
MAX_BYTES = 32 * 1024 * 1024


def authorize(
    action: int,
    first: str | None,
    second: str | None,
    database_name: str | None,
    trigger: str | None,
) -> int:
    """Default-deny SQLite operations, including PRAGMAs and extension functions."""
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and database_name in {"main", None} and first in _TABLES:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and (second or "").casefold() in _FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


@contextmanager
def read_session(path: Path) -> Iterator[sqlite3.Connection]:
    """Hold an authorized read-only snapshot across answer and witness queries."""
    with database(path) as conn:
        conn.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_048_576)
        conn.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 262_144)
        conn.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 100)
        conn.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 50)
        conn.set_authorizer(authorize)
        yield conn


def query(
    conn: sqlite3.Connection, sql: str, params: dict[str, str | int] | None = None
) -> QueryResult:
    """Run on an authorized connection. Fail rather than truncate a financial result."""
    validate_sql(sql)
    bindings = params or {}
    steps_left = 30_000

    def too_expensive() -> bool:
        nonlocal steps_left
        steps_left -= 1
        return steps_left <= 0

    conn.set_progress_handler(too_expensive, 1000)
    try:
        rows = []
        size = 0
        cursor = conn.execute(sql, bindings)
        columns = tuple(d[0] for d in cursor.description)
        for row in cursor:
            size += sum(
                len(v) if isinstance(v, bytes) else len(v) * 4 if isinstance(v, str) else 8
                for v in row
            )
            if len(rows) >= MAX_ROWS or size > MAX_BYTES:
                raise ValueError("Result too large. Narrow the date range or add LIMIT.")
            rows.append(tuple(row))
        return QueryResult(sql, dict(bindings), columns, tuple(rows))
    except sqlite3.Error as exc:
        raise ValueError(f"Read-only SQL error: {exc}") from exc
    finally:
        conn.set_progress_handler(None, 0)


def execute_readonly(
    path: Path, sql: str, params: dict[str, str | int] | None = None
) -> QueryResult:
    """Run one prechecked SELECT in a fresh mode=ro connection."""
    with read_session(path) as conn:
        return query(conn, sql, params)
