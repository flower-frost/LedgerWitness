"""The small, explicit subset of ledger columns used by the detectors."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ledgerwitness.models import Kind

EVENT_SQL = """SELECT id, occurred_at, merchant, merchant_key, category, kind,
       amount_cents, net_cents, refunded_cents, matched_expense_id, match_method
FROM ledger
ORDER BY occurred_at, id"""


@dataclass(frozen=True, slots=True)
class Event:
    """One row of EVENT_SQL, including the result of refund reconciliation."""

    id: int
    occurred_at: str
    merchant: str
    merchant_key: str
    category: str
    kind: Kind
    amount_cents: int
    net_cents: int
    refunded_cents: int
    matched_expense_id: int | None
    match_method: str | None

    @property
    def when(self) -> datetime:
        return datetime.fromisoformat(self.occurred_at)
