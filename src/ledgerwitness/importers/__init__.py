"""Bill readers independent of SQLite and terminal output."""

from __future__ import annotations

from .csv_reader import parse_statement

__all__ = ["parse_statement"]
