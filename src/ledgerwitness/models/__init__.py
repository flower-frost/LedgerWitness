"""Immutable records shared by the import, reporting and audit layers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

type Source = Literal["wechat", "alipay", "generic"]
type Kind = Literal["expense", "income", "transfer", "refund"]
type Severity = Literal["high", "medium", "info"]
type Scalar = int | str | float | bytes | None


@dataclass(frozen=True, slots=True)
class Transaction:
    """A normalized event. Amounts are unsigned; kind carries the direction."""

    source: Source
    occurred_at: str
    merchant: str
    merchant_key: str
    description: str
    category: str
    kind: Kind
    amount_cents: int
    status: str
    external_id: str | None = None
    refund_of: str | None = None
    declared_refund_cents: int = 0


@dataclass(frozen=True, slots=True)
class Statement:
    """A fully validated CSV, before any database write."""

    source: Source
    file_sha256: str
    transactions: tuple[Transaction, ...]
    ignored_rows: int


@dataclass(frozen=True, slots=True)
class ImportResult:
    """Row counts. Transfers and refunds describe the input, including duplicates."""

    source: Source
    total_rows: int
    imported: int
    duplicates: int
    ignored_rows: int
    transfers: int
    refunds: int
    updated: int = 0


@dataclass(frozen=True, slots=True)
class AuditFinding:
    """A reproducible rule hit and its evidence in the current ledger."""

    rule: str
    severity: Severity
    merchant: str
    amount_cents: int
    reason: str
    witness_tx_ids: tuple[int, ...]
    details: dict[str, str | int]


@dataclass(frozen=True, slots=True)
class QueryResult:
    """Positional rows preserve duplicate column aliases from arbitrary SQL."""

    sql: str
    params: dict[str, str | int]
    columns: tuple[str, ...]
    rows: tuple[tuple[Scalar, ...], ...]

    def records(self) -> list[dict[str, Scalar]]:
        """Convert known, uniquely named query columns to dictionaries."""
        if len(set(self.columns)) != len(self.columns):
            raise ValueError("Ambiguous result column names.")
        return [dict(zip(self.columns, row, strict=True)) for row in self.rows]
