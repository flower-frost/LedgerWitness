"""Run the same pure rules for a stored audit or a read-only question."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from ledgerwitness.models import AuditFinding
from ledgerwitness.period import validate_month
from ledgerwitness.storage.database import database

from .evidence import EVENT_SQL, Event
from .recurring import recurring
from .rules import duplicates, exclusions, outliers

RULES_VERSION = 1


def detect(
    events: list[Event],
    month: str | None = None,
    window_minutes: int = 10,
    focus: str = "all",
) -> list[AuditFinding]:
    """Use prior history for context, filtering by the triggering charge's month."""
    validate_month(month)
    if not 1 <= window_minutes <= 1440:
        raise ValueError("Duplicate window must be between 1 and 1440 minutes.")
    if focus not in {"all", "recurring", "duplicates"}:
        raise ValueError("Unknown audit focus.")
    charges = [
        row for row in events
        if row.net_cents > 0 and (not month or row.occurred_at[:7] <= month)
    ]
    active = [row for row in charges if not row.refunded_cents]
    findings = []
    if focus in {"all", "recurring"}:
        findings.extend(recurring(active))
    if focus in {"all", "duplicates"}:
        findings.extend(duplicates(active, window_minutes))
    if focus == "all":
        findings.extend(outliers(charges))
    if month:
        targets = {row.id for row in charges if row.occurred_at[:7] == month}
        findings = [f for f in findings if f.witness_tx_ids[-1] in targets]
    if focus == "all":
        findings.extend(exclusions(events, month))
    order = {"high": 0, "medium": 1, "info": 2}
    return sorted(findings, key=lambda f: (order[f.severity], f.rule, f.witness_tx_ids))


def run_audit(
    path: Path, month: str | None = None, window_minutes: int = 10
) -> list[AuditFinding]:
    """Record one audit atomically without adding timestamps to its public results."""
    with database(path, write=True) as conn:
        events = [Event(**dict(row)) for row in conn.execute(EVENT_SQL)]
        findings = detect(events, month, window_minutes)
        conn.execute(
            """INSERT INTO audit_runs
               (month, window_minutes, rules_version, transaction_count, findings_json)
               VALUES (?,?,?,?,?)""",
            (month, window_minutes, RULES_VERSION, len(events),
             json.dumps([asdict(f) for f in findings], ensure_ascii=False, sort_keys=True)),
        )
    return findings
