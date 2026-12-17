"""Test each independent read barrier, then the end-to-end database invariants."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from ledgerwitness.query.validate import validate_sql
from ledgerwitness.storage.database import database
from ledgerwitness.storage.sandbox import authorize, execute_readonly, read_session


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE transactions", "DELETE FROM transactions",
        "UPDATE transactions SET amount_cents=1",
        "INSERT INTO audit_runs(id) VALUES (1)", "ATTACH DATABASE ':memory:' AS other",
        "DETACH DATABASE main", "ALTER TABLE transactions RENAME TO lost", "PRAGMA query_only=OFF",
        "VACUUM", "BEGIN", "CREATE TEMP TABLE x(a)", "SELECT 1; DELETE FROM transactions",
        "/* safe? */ WITH c AS (SELECT 1) DELETE FROM transactions",
        "WITH c AS (SELECT 1) VALUES (2)", "SELECT 1; /* end */ SELECT 2",
        "SELECT 1;;", "SELECT 1\x00", "SELECT FROM", "", "EXPLAIN SELECT 1",
        "SELECT load_extension('not-a-library')", "SELECT * FROM pragma_database_list",
        "WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM r) SELECT * FROM r",
    ],
)
def test_unsafe_or_invalid_sql_is_rejected(db: Path, sql: str) -> None:
    old = db.read_bytes()
    with pytest.raises(ValueError):
        execute_readonly(db, sql)
    assert db.read_bytes() == old


def test_authorizer_without_prescreen(db: Path) -> None:
    # Even on a writable connection the callback itself must deny changes.
    with database(db, write=True) as conn:
        conn.set_authorizer(authorize)
        try:
            assert conn.execute("SELECT count(*) FROM transactions").fetchone()[0] == 0
            for statement in (
                "DELETE FROM transactions", "DROP TABLE transactions", "PRAGMA query_only=OFF",
                "ATTACH DATABASE ':memory:' AS aux", "COMMIT", "SELECT load_extension('x')",
            ):
                with pytest.raises(sqlite3.DatabaseError):
                    conn.execute(statement)
        finally:
            conn.set_authorizer(None)


def test_query_only_and_uri_are_independent(db: Path) -> None:
    with database(db) as conn:
        assert conn.execute("PRAGMA query_only").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM transactions")
        conn.execute("PRAGMA query_only=OFF")
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM transactions")


def test_sandbox_also_refuses_pragmas_directly(db: Path) -> None:
    with read_session(db) as conn, pytest.raises(sqlite3.DatabaseError):
        conn.execute("PRAGMA user_version")


def test_select_cte_and_literals(sample: Path) -> None:
    sql = """-- report
    WITH active AS (SELECT net_cents FROM ledger WHERE net_cents>0)
    SELECT sum(net_cents), 'it''s; fine', 'DROP' FROM active; /* tail */"""
    assert execute_readonly(sample, sql).rows == ((79450, "it's; fine", "DROP"),)
    assert execute_readonly(sample, "SELECT :n + 1", {"n": 4}).rows == ((5,),)


def test_duplicate_aliases_are_not_lost(db: Path) -> None:
    result = execute_readonly(db, "SELECT 1 AS a, 2 AS a")
    assert result.columns == ("a", "a") and result.rows == ((1, 2),)
    with pytest.raises(ValueError):
        result.records()


def test_precheck_requires_an_outer_select() -> None:
    with pytest.raises(ValueError):
        validate_sql("WITH c AS (SELECT 1) VALUES(1)")


def test_missing_database_stays_missing(tmp_path: Path) -> None:
    missing = tmp_path / "missing.db"
    with pytest.raises(ValueError):
        execute_readonly(missing, "SELECT 1")
    assert not missing.exists()


def test_budget_never_silently_truncates(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ledgerwitness.storage.sandbox.MAX_ROWS", 1)
    with pytest.raises(ValueError, match="Result too large"):
        execute_readonly(db, "SELECT 1 UNION ALL SELECT 2")


def test_parameters_and_strings_do_not_become_statements(db: Path) -> None:
    value = "O'Reilly; DROP TABLE ledger"
    query = "SELECT :value, replace('a;b', ';', ','), 'quote'';'; -- allowed terminator"
    assert execute_readonly(db, query, {"value": value}).rows == ((value, "a,b", "quote';"),)


@pytest.mark.parametrize(
    "code",
    [
        sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_ATTACH,
        sqlite3.SQLITE_DETACH, sqlite3.SQLITE_ALTER_TABLE, sqlite3.SQLITE_DROP_TABLE,
        sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_PRAGMA, 999999,
    ],
)
def test_authorizer_is_default_deny(code: int) -> None:
    assert authorize(code, "transactions", "amount_cents", "main", None) == sqlite3.SQLITE_DENY
