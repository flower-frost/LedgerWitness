"""Calendar-based recurring charges and price changes."""

from __future__ import annotations

from calendar import monthrange
from collections import defaultdict
from datetime import date

from ledgerwitness.models import AuditFinding
from ledgerwitness.money import format_cents

from .evidence import Event

_INTERVALS = (("monthly", 1, 3), ("quarterly", 3, 5), ("yearly", 12, 7))


def _cadence(start: date, end: date) -> str | None:
    if abs((end - start).days - 7) <= 1:
        return "weekly"
    for name, months, tolerance in _INTERVALS:
        year, month = divmod(start.year * 12 + start.month - 1 + months, 12)
        if year > 9999:
            continue
        day = min(start.day, monthrange(year, month + 1)[1])
        if abs((end - date(year, month + 1, day)).days) <= tolerance:
            return name
    return None


def _inspect(run: list[Event], cadence: str | None) -> list[AuditFinding]:
    if not cadence or len(run) < 3:
        return []
    # Require a repeated base price before interpreting a rise as a possible increase.
    if run[0].amount_cents != run[1].amount_cents:
        return []
    last = run[-1]
    ids = tuple(item.id for item in run)
    findings = [
        AuditFinding(
            "recurring", "medium", last.merchant, last.amount_cents,
            f"{len(run)} consecutive {cadence} charges. Verify renewal settings.",
            ids, {"period": cadence, "payments": len(run), "latest_at": last.occurred_at},
        )
    ]
    for index in range(2, len(run)):
        before, after = run[index - 1], run[index]
        increase = after.amount_cents - before.amount_cents
        if increase > 0:
            findings.append(
                AuditFinding(
                    "price_hike", "medium", after.merchant, increase,
                    f"{cadence.title()} price rose from {format_cents(before.amount_cents)} "
                    f"to {format_cents(after.amount_cents)}.",
                    ids[:index + 1],
                    {"period": cadence, "previous_cents": before.amount_cents,
                     "new_cents": after.amount_cents, "changed_at": after.occurred_at},
                )
            )
    return findings


def recurring(charges: list[Event]) -> list[AuditFinding]:
    """Find three or more consecutive payments on a weekly or calendar cadence."""
    merchants: dict[str, list[Event]] = defaultdict(list)
    for tx in charges:
        group = merchants[tx.merchant_key]
        if group and group[-1].when.date() == tx.when.date():
            continue
        group.append(tx)
    result = []
    for group in merchants.values():
        run = [group[0]]
        cadence = None
        for tx in group[1:]:
            interval = _cadence(run[-1].when.date(), tx.when.date())
            if interval != cadence or interval is None:
                result.extend(_inspect(run, cadence))
                run = [run[-1]]
                cadence = interval
            run.append(tx)
        result.extend(_inspect(run, cadence))
    return result
