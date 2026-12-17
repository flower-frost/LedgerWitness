"""Net spending reports and the SQL needed to independently reproduce them."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ledgerwitness.period import month_bounds, validate_month

from .sandbox import query, read_session

RANGE = "occurred_at >= :start AND occurred_at < :end"
WITNESS_COLUMNS = (
    "id, occurred_at, merchant, category, kind, amount_cents, "
    "refunded_cents, net_cents, matched_expense_id"
)


def witness_sql(selection: str) -> str:
    """Attach linked refund events even when they occurred outside the purchase month."""
    return f"""WITH chosen AS ({selection})
SELECT {WITNESS_COLUMNS}
FROM ledger
WHERE id IN (SELECT id FROM chosen)
   OR matched_expense_id IN (SELECT id FROM chosen)
ORDER BY occurred_at, id"""


def summary(path: Path, month: str | None = None) -> dict[str, Any]:
    """Compute totals and rankings in one snapshot using only integer SUMs."""
    validate_month(month)
    params = month_bounds(month) if month else {}
    condition = RANGE if month else "1"
    statements = {
        "totals": f"""SELECT COUNT(*) AS transaction_count,
       COALESCE(SUM(net_cents + refunded_cents), 0) AS gross_expense_cents,
       COALESCE(SUM(net_cents), 0) AS net_expense_cents,
       COALESCE(SUM(income_cents), 0) AS income_cents,
       COALESCE(SUM(transfer_cents), 0) AS excluded_transfer_cents,
       COALESCE(SUM(refunded_cents), 0) AS refunded_cents,
       COALESCE(SUM(unmatched_refund_cents), 0) AS unmatched_refund_cents
FROM ledger WHERE {condition}""",
        "categories": f"""SELECT category, SUM(net_cents) AS net_cents, COUNT(*) AS payments
FROM ledger WHERE {condition} AND net_cents > 0
GROUP BY category ORDER BY net_cents DESC, category""",
        "top_merchants": f"""SELECT MIN(merchant) AS merchant, SUM(net_cents) AS net_cents,
       COUNT(*) AS payments
FROM ledger WHERE {condition} AND net_cents > 0
GROUP BY merchant_key ORDER BY net_cents DESC, merchant_key LIMIT 5""",
        "witnesses": witness_sql(f"SELECT id FROM ledger WHERE {condition}"),
    }
    with read_session(path) as conn:
        results = {key: query(conn, sql, params) for key, sql in statements.items()}
    return {
        "month": month,
        **results["totals"].records()[0],
        "categories": results["categories"].records(),
        "top_merchants": results["top_merchants"].records(),
        "sql": statements,
        "params": params,
        "witness_tx_ids": [row[0] for row in results["witnesses"].rows],
    }
