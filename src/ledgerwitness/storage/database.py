"""Open local SQLite files with explicit ownership, transaction and cleanup rules."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from .schema import APPLICATION_ID, SCHEMA, SCHEMA_VERSION


def _check_schema(conn: sqlite3.Connection, create: bool) -> None:
    app_id = conn.execute("PRAGMA application_id").fetchone()[0]
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if (app_id, version) == (APPLICATION_ID, SCHEMA_VERSION):
        return
    if (
        create
        and not app_id
        and not version
        and not conn.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone()
    ):
        for sql in SCHEMA:
            conn.execute(sql)
        return
    raise ValueError("Expected a LedgerWitness v1 database. Check --db or run init.")


@contextmanager
def database(
    path: Path, *, write: bool = False, create: bool = False
) -> Iterator[sqlite3.Connection]:
    """Hold one consistent snapshot. Only init and import may create a ledger."""
    if create and not write:
        raise ValueError("Database creation needs a write transaction.")
    path = path.expanduser().resolve()
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    elif not path.is_file():
        raise ValueError("Database not found. Run ledgerwitness init or check --db.")
    mode = "rwc" if create else "rw" if write else "ro"
    uri = f"{path.as_uri()}?mode={mode}"
    with closing(sqlite3.connect(uri, uri=True, autocommit=True)) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA trusted_schema = OFF")
        if not write:
            conn.execute("PRAGMA query_only = ON")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        _check_schema(conn, create)
        yield conn
        if write:
            conn.execute("COMMIT")
        # Closing SQLite also rolls back an unfinished write on every error path.


def initialize(path: Path) -> None:
    """Create a ledger without overwriting an existing database."""
    with database(path, write=True, create=True):
        pass
