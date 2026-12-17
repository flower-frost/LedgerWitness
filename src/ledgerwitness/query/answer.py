"""Execute a plan on one sandbox snapshot and derive every answer from returned rows."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from ledgerwitness.audit.engine import detect
from ledgerwitness.audit.evidence import Event
from ledgerwitness.money import format_cents
from ledgerwitness.storage.sandbox import query, read_session

from .offline import OfflinePlanner
from .planner import QueryPlan, QueryPlanner


def verify_evidence(
    intent: str, results: list[dict[str, Any]], witnesses: list[dict[str, Any]]
) -> None:
    """Reject financial results that do not reconcile to their individual evidence rows."""
    problem = "Query result does not reconcile with its transaction evidence."
    if any(
        type(row.get("net_cents")) is not int or row["net_cents"] < 0
        for row in (*results, *witnesses)
    ):
        raise ValueError(problem)
    if any(type(row.get("id")) is not int for row in witnesses):
        raise ValueError(problem)
    if len({row["id"] for row in witnesses}) != len(witnesses):
        raise ValueError(problem)
    if intent == "total":
        expected = sum(row["net_cents"] for row in witnesses)
        if len(results) != 1 or results[0]["net_cents"] != expected:
            raise ValueError(problem)
        return
    key = {"categories": "category", "trend": "month", "top": "id"}[intent]
    groups: Counter[str | int] = Counter()
    for row in witnesses:
        if not row["net_cents"]:
            continue
        bucket = row["occurred_at"][:7] if intent == "trend" else row[key]
        groups[bucket] += row["net_cents"]
    reported = {row.get(key): row["net_cents"] for row in results}
    if len(reported) != len(results) or reported != dict(groups):
        raise ValueError(problem)


def _conclusion(plan: QueryPlan, rows: list[dict[str, Any]], chinese: bool) -> str:
    if plan.intent == "total":
        label = "净支出" if chinese else "Net spending"
        return f"{plan.subject} {label} {format_cents(rows[0]['net_cents'])}".strip()
    if not rows:
        return "没有找到符合条件的记录。" if chinese else "No matching records."
    lines = []
    for row in rows:
        if plan.intent in {"recurring", "duplicates"}:
            labels = {
                "recurring": "疑似自动续费", "price_hike": "涨价", "duplicate": "疑似重复扣款"
            }
            rule = labels[row["rule"]] if chinese else row["rule"]
            period = row["details"].get("period", "")
            lines.append(
                f"{row['merchant']} {rule} {format_cents(row['amount_cents'])} {period}".strip()
            )
        else:
            key = {"categories": "category", "trend": "month", "top": "merchant"}[plan.intent]
            lines.append(f"{row[key]} {format_cents(row['net_cents'])}")
    return "\n".join(lines)


def ask(path: Path, question: str, planner: QueryPlanner | None = None) -> dict[str, Any]:
    """Use the same read-only gate for planner SQL and its detailed evidence query."""
    plan = (planner or OfflinePlanner()).plan(question)
    with read_session(path) as conn:
        records = query(conn, plan.sql, plan.params).records()
        if plan.intent in {"recurring", "duplicates"}:
            events = [Event(**row) for row in records]
            findings = detect(events, plan.month, focus=plan.intent)
            evidence_ids = {tx_id for finding in findings for tx_id in finding.witness_tx_ids}
            witnesses = [row for row in records if row["id"] in evidence_ids]
            results = [asdict(finding) for finding in findings]
        else:
            if not plan.witness_sql:
                raise ValueError("A financial query requires evidence SQL.")
            witnesses = query(conn, plan.witness_sql, plan.params).records()
            results = records
            verify_evidence(plan.intent, results, witnesses)
    return {
        "intent": plan.intent,
        "month": plan.month,
        "answer": _conclusion(plan, results, bool(re.search(r"[\u3400-\u9fff]", question))),
        "sql": plan.sql,
        "params": plan.params,
        "witness_sql": plan.witness_sql,
        "results": results,
        "witness_count": len(witnesses),
        "witness_rows": witnesses,
    }
