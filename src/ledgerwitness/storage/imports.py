"""Stable event identity and atomic, repeatable statement loading."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from ledgerwitness.importers import parse_statement
from ledgerwitness.models import ImportResult, Statement, Transaction

from .database import database
from .netting import reconcile

_INSERT = """
    INSERT INTO transactions (
        batch_id, fingerprint, source, occurred_at, merchant, merchant_key,
        description, category, kind, amount_cents, status, external_id,
        refund_of, declared_refund_cents
    ) VALUES (
        :batch_id, :fingerprint, :source, :occurred_at, :merchant, :merchant_key,
        :description, :category, :kind, :amount_cents, :status, :external_id,
        :refund_of, :declared_refund_cents
    )
    ON CONFLICT(fingerprint) DO NOTHING
"""


def fingerprint(tx: Transaction, occurrence: int = 1) -> str:
    """Hash immutable normalized fields. Retain repeated no-ID rows within one file."""
    identity = (
        tx.source, tx.external_id, tx.occurred_at, tx.merchant_key,
        tx.kind, tx.amount_cents, tx.refund_of,
    )
    if not tx.external_id:
        identity = (*identity, tx.description.casefold(), occurrence)
    payload = json.dumps(identity, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _store(conn: sqlite3.Connection, bill: Statement) -> ImportResult:
    total = len(bill.transactions) + bill.ignored_rows
    batch = conn.execute(
        """INSERT INTO import_batches(source, file_sha256, total_rows, ignored_rows)
           VALUES (?,?,?,?) ON CONFLICT(source, file_sha256) DO NOTHING RETURNING id""",
        (bill.source, bill.file_sha256, total, bill.ignored_rows),
    ).fetchone()
    inserted = updated = 0
    seen: Counter[str] = Counter()
    if batch is not None:
        for tx in bill.transactions:
            digest = fingerprint(tx)
            if not tx.external_id:
                seen[digest] += 1
                digest = fingerprint(tx, seen[digest])
            values = asdict(tx) | {"batch_id": batch[0], "fingerprint": digest}
            try:
                changed = conn.execute(_INSERT, values).rowcount
            except sqlite3.IntegrityError as exc:
                raise ValueError(
                    "Conflicting transaction ID or invalid row. Import rolled back."
                ) from exc
            inserted += changed
            if not changed and tx.declared_refund_cents:
                # A later statement may report a larger cumulative refund.
                updated += conn.execute(
                    """UPDATE transactions SET status = ?, declared_refund_cents = ?
                       WHERE fingerprint = ? AND declared_refund_cents < ?""",
                    (tx.status, tx.declared_refund_cents, digest, tx.declared_refund_cents),
                ).rowcount
        if inserted or updated:
            reconcile(conn)
    return ImportResult(
        source=bill.source,
        total_rows=total,
        imported=inserted,
        duplicates=len(bill.transactions) - inserted - updated,
        ignored_rows=bill.ignored_rows,
        transfers=sum(tx.kind == "transfer" for tx in bill.transactions),
        refunds=sum(
            tx.kind == "refund" or tx.declared_refund_cents > 0 for tx in bill.transactions
        ),
        updated=updated,
    )


def import_file(db: Path, path: Path, source: str = "auto") -> ImportResult:
    """Validate before opening the database and commit the entire batch atomically."""
    bill = parse_statement(path, source)
    with database(db, write=True, create=True) as conn:
        return _store(conn, bill)
