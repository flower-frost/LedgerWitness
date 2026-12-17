"""A planner returns data, never a connection, executable code or an invented total."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

type Intent = Literal["total", "categories", "trend", "top", "recurring", "duplicates"]


@dataclass(frozen=True, slots=True)
class QueryPlan:
    """A parameterized read and an optional query for its supporting transactions."""

    intent: Intent
    sql: str
    params: dict[str, str | int]
    witness_sql: str | None
    month: str | None = None
    subject: str = ""


class QueryPlanner(Protocol):
    """Translate a supported question to SQL without inspecting the database."""

    def plan(self, question: str) -> QueryPlan:
        """Raise ValueError rather than guessing an unsupported question."""
        ...
