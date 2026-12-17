"""Short-window charges, robust category anomalies, and excluded cash flows."""

from __future__ import annotations

from collections import defaultdict, deque
from datetime import timedelta
from statistics import median_low

from ledgerwitness.models import AuditFinding
from ledgerwitness.money import format_cents

from .evidence import Event


def duplicates(charges: list[Event], minutes: int) -> list[AuditFinding]:
    """Flag adjacent matching charges at most minutes apart, including the boundary."""
    previous: dict[tuple[str, int], Event] = {}
    result = []
    for tx in charges:
        key = tx.merchant_key, tx.amount_cents
        before = previous.get(key)
        previous[key] = tx
        if before is None:
            continue
        elapsed = tx.when - before.when
        if elapsed <= timedelta(minutes=minutes):
            seconds = elapsed // timedelta(seconds=1)
            result.append(
                AuditFinding(
                    "duplicate", "high", tx.merchant, tx.amount_cents,
                    f"Two equal charges {seconds}s apart. Check both receipts.",
                    (before.id, tx.id),
                    {"window_minutes": minutes, "seconds_apart": seconds,
                     "first_at": before.occurred_at, "second_at": tx.occurred_at},
                )
            )
    return result


def outliers(charges: list[Event]) -> list[AuditFinding]:
    """Use only the preceding 31 charges per category and exact lower medians."""
    history: dict[str, deque[Event]] = defaultdict(lambda: deque(maxlen=31))
    result = []
    for tx in charges:
        baseline = history[tx.category]
        if len(baseline) >= 5:
            prices = [entry.net_cents for entry in baseline]
            center = median_low(prices)
            mad = median_low(abs(value - center) for value in prices)
            if tx.net_cents >= 3 * center and tx.net_cents - center > 6 * mad:
                result.append(
                    AuditFinding(
                        "outlier", "medium", tx.merchant, tx.net_cents,
                        f"{tx.category}: at least 3x median {format_cents(center)} "
                        f"and above median + 6 MAD ({format_cents(mad)} MAD).",
                        (*(entry.id for entry in baseline), tx.id),
                        {"category": tx.category, "median_cents": center, "mad_cents": mad,
                         "sample_size": len(prices), "occurred_at": tx.occurred_at},
                    )
                )
        baseline.append(tx)
    return result


def exclusions(events: list[Event], month: str | None) -> list[AuditFinding]:
    """Show each netting decision, including unmatched credits, for manual review."""
    links: dict[int, list[Event]] = defaultdict(list)
    for event in events:
        if event.matched_expense_id is not None:
            links[event.matched_expense_id].append(event)
    result = []
    for tx in events:
        if month and tx.occurred_at[:7] != month:
            continue
        if tx.kind == "transfer":
            result.append(
                AuditFinding(
                    "transfer", "info", tx.merchant, tx.amount_cents,
                    "Neutral or internal transfer excluded from spending and income.",
                    (tx.id,), {"occurred_at": tx.occurred_at},
                )
            )
        elif tx.kind == "expense" and tx.refunded_cents:
            credits = links[tx.id]
            result.append(
                AuditFinding(
                    "refund", "info", tx.merchant, tx.refunded_cents,
                    "Refund applied once to the original purchase.",
                    (tx.id, *(credit.id for credit in credits)),
                    {"purchase_cents": tx.amount_cents, "net_cents": tx.net_cents,
                     "method": ",".join(c.match_method or "" for c in credits) or "status"},
                )
            )
        elif tx.kind == "refund" and tx.matched_expense_id is None:
            result.append(
                AuditFinding(
                    "unmatched_refund", "info", tx.merchant, tx.amount_cents,
                    "No unambiguous purchase. Credit excluded from income, check manually.",
                    (tx.id,), {"occurred_at": tx.occurred_at},
                )
            )
    return result
