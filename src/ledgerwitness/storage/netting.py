"""Pair refunds against the whole ledger, independently of file arrival order."""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta


def reconcile(conn: sqlite3.Connection) -> None:
    """Prefer order references, then unique same-source exact matches within 90 days."""
    charges: dict[tuple[str, str], sqlite3.Row] = {}
    groups: dict[tuple[str, str, int], list[sqlite3.Row]] = defaultdict(list)
    refunds: list[sqlite3.Row] = []
    remaining: dict[int, int] = {}
    for row in conn.execute(
        """SELECT id, source, merchant_key, amount_cents, kind, occurred_at,
                  external_id, refund_of, declared_refund_cents
           FROM transactions WHERE kind IN ('expense','refund')
           ORDER BY occurred_at, fingerprint"""
    ):
        if row["kind"] == "refund":
            refunds.append(row)
            continue
        if row["external_id"]:
            charges[row["source"], row["external_id"]] = row
        groups[row["source"], row["merchant_key"], row["amount_cents"]].append(row)
        remaining[row["id"]] = row["amount_cents"]

    matches: list[tuple[int, int, str]] = []
    unreferenced: list[sqlite3.Row] = []
    for refund in refunds:
        reference = refund["refund_of"] or refund["external_id"]
        charge = charges.get((refund["source"], reference))
        if charge is None:
            if not refund["refund_of"]:
                unreferenced.append(refund)
            continue
        identifier = charge["id"]
        if (
            charge["occurred_at"] <= refund["occurred_at"]
            and remaining[identifier] >= refund["amount_cents"]
        ):
            remaining[identifier] -= refund["amount_cents"]
            matches.append((refund["id"], identifier, "reference"))

    for refund in unreferenced:
        amount = refund["amount_cents"]
        when = datetime.fromisoformat(refund["occurred_at"])
        candidates = [
            row
            for row in groups[refund["source"], refund["merchant_key"], amount]
            if remaining[row["id"]] == amount
            and timedelta(0) <= when - datetime.fromisoformat(row["occurred_at"])
            <= timedelta(days=90)
        ]
        flagged = [row for row in candidates if row["declared_refund_cents"] == amount]
        if len(flagged) == 1:
            candidates = flagged
        if len(candidates) == 1:
            identifier = candidates[0]["id"]
            remaining[identifier] = 0
            matches.append((refund["id"], identifier, "merchant_amount"))

    conn.execute("DELETE FROM refund_matches")
    conn.executemany(
        "INSERT INTO refund_matches(refund_id, expense_id, method) VALUES (?,?,?)", matches
    )
