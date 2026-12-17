"""A conservative precheck. SQLite parsing and authorization remain mandatory."""

from __future__ import annotations

import re

_FORBIDDEN = frozenset(
    [
        "INSERT",
        "UPDATE",
        "DELETE",
        "DROP",
        "CREATE",
        "ALTER",
        "ATTACH",
        "DETACH",
        "PRAGMA",
        "BEGIN",
        "COMMIT",
        "ROLLBACK",
        "SAVEPOINT",
        "RELEASE",
        "VACUUM",
        "REINDEX",
        "ANALYZE",
        "EXPLAIN",
        "RECURSIVE",
    ]
)
_TOKEN = re.compile(
    r"""(?P<ignore>\s+|--[^\n]*|/\*.*?\*/)"""
    r"""|(?P<quoted>'(?:[^']|'')*'|"(?:[^"]|"")*"|\[[^\]]*\]|"""
    r"""\x60(?:[^\x60]|\x60\x60)*\x60)"""
    r"""|(?P<word>[a-zA-Z_][a-zA-Z_0-9$]*)|(?P<other>.)""",
    re.DOTALL,
)


def validate_sql(sql: str) -> None:
    """Accept one SELECT or nonrecursive WITH ... SELECT, optionally terminated by ';'."""
    if len(sql) > 65_536 or "\0" in sql:
        raise ValueError("Invalid SQL length or NUL byte.")
    first = None
    selected = finished = False
    depth = 0
    for token in _TOKEN.finditer(sql):
        if token.lastgroup == "ignore":
            continue
        if finished:
            raise ValueError("Only one read-only SQL statement is allowed.")
        value = token[0].upper()
        if first is None:
            if value not in {"SELECT", "WITH"}:
                raise ValueError("Read-only SQL must start with SELECT or WITH.")
            first = value
        if token.lastgroup == "word":
            if value in _FORBIDDEN or (value == "REPLACE" and not selected and depth == 0):
                raise ValueError(f"Read-only SQL rejected keyword {value}.")
            if value == "SELECT" and depth == 0:
                selected = True
        if value == "(":
            depth += 1
        elif value == ")":
            depth -= 1
        elif value == ";":
            finished = True
    if not selected or depth:
        raise ValueError("Expected SELECT or WITH ... SELECT.")
