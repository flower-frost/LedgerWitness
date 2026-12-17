"""Bilingual planning, evidence, and isolation of future planner implementations."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from ledgerwitness.query.answer import ask
from ledgerwitness.query.offline import OfflinePlanner
from ledgerwitness.query.planner import QueryPlan
from ledgerwitness.storage.sandbox import execute_readonly


@pytest.mark.parametrize(
    "question",
    [
        "2026-03 吃饭花了多少钱？", "2026年3月餐饮一共花了多少", "3月吃饭花了多少钱",
        "这个月餐饮美食支出", "本月吃饭花了多少", "how much did I spend on food this month?",
        "food spending in 2026-03", "How much did I spend on dining in 2026-03?",
    ],
)
def test_bilingual_food_total_and_evidence(sample: Path, question: str) -> None:
    result = ask(sample, question, OfflinePlanner(today=date(2026, 3, 17)))
    assert result["month"] == "2026-03"
    assert result["results"] == [{"net_cents": 36780}]
    assert "¥367.80" in result["answer"]
    assert result["witness_count"] == 8
    assert sum(row["net_cents"] for row in result["witness_rows"]) == 36780
    assert execute_readonly(sample, result["sql"], result["params"]).records() == result["results"]
    replay = execute_readonly(sample, result["witness_sql"], result["params"])
    assert replay.records() == result["witness_rows"]


@pytest.mark.parametrize("question", ["按分类汇总支出", "spending by category"])
def test_category_breakdown(sample: Path, question: str) -> None:
    data = ask(sample, question)
    assert data["results"][0] == {"category": "餐饮美食", "net_cents": 36780}
    assert sum(row["net_cents"] for row in data["results"]) == 79450


@pytest.mark.parametrize(
    "question", ["最贵的5笔消费", "Top 5 expenses", "5 most expensive purchases"]
)
def test_top_five_uses_net_not_gross(sample: Path, question: str) -> None:
    result = ask(sample, question)
    assert [row["net_cents"] for row in result["results"]] == [26800, 14000, 6820, 4630, 4200]
    assert result["witness_count"] == 6
    assert result["witness_rows"][1]["kind"] == "expense"
    assert any(row["kind"] == "refund" for row in result["witness_rows"])


@pytest.mark.parametrize("question", ["每月消费趋势", "monthly spending trend"])
def test_trends_are_calendar_ordered(sample: Path, question: str) -> None:
    assert ask(sample, question)["results"] == [
        {"month": "2026-01", "net_cents": 1500},
        {"month": "2026-02", "net_cents": 1500},
        {"month": "2026-03", "net_cents": 76450},
    ]


@pytest.mark.parametrize(
    "question",
    ["北门咖啡一共花了多少", "我在北门咖啡花了多少钱", "how much did I spend at 北门咖啡?"]
)
def test_merchant_bound_parameter(sample: Path, question: str) -> None:
    result = ask(sample, question)
    assert result["results"] == [{"net_cents": 3600}]
    assert "北门咖啡" not in result["sql"]
    assert result["params"] == {"merchant": "北门咖啡"}


def test_merchant_wildcards_and_quotes_are_data(sample: Path) -> None:
    result = ask(sample, "how much did I spend at O'Reilly %; drop table transactions?")
    assert result["witness_count"] == 0
    assert "drop table" not in result["sql"].lower()
    assert result["results"] == [{"net_cents": 0}]


@pytest.mark.parametrize("question", ["有哪些自动续费", "recurring subscriptions", "subscriptions"])
def test_ask_reuses_recurring_detector_without_writes(sample: Path, question: str) -> None:
    data = ask(sample, question)
    assert {finding["rule"] for finding in data["results"]} == {"recurring", "price_hike"}
    assert [row["id"] for row in data["witness_rows"]] == [1, 2, 15]
    assert execute_readonly(sample, "SELECT COUNT(*) FROM audit_runs").rows == ((0,),)


@pytest.mark.parametrize("question", ["有没有重复扣款", "any duplicate charges?"])
def test_ask_duplicate_evidence(sample: Path, question: str) -> None:
    data = ask(sample, question)
    assert data["witness_count"] == 2
    assert data["results"][0]["witness_tx_ids"] == (8, 9)


def test_empty_and_relative_month(db: Path) -> None:
    result = ask(db, "last month food spending", OfflinePlanner(today=date(2026, 1, 1)))
    assert result["month"] == "2025-12"
    assert "¥0.00" in result["answer"]
    assert result["witness_count"] == 0


@pytest.mark.parametrize(
    "question", ["明天的天气", "will I be rich?", "去年买房花了多少钱", "food spending tomorrow",
                 "this month last month expenses", "predict spending by category", ""]
)
def test_unknown_question_fails_closed(db: Path, question: str) -> None:
    with pytest.raises(ValueError, match="Unsupported question"):
        ask(db, question)


@pytest.mark.parametrize("attack_evidence", [True, False])
def test_untrusted_query_plan_is_always_sandboxed(db: Path, attack_evidence: bool) -> None:
    class UnsafePlanner:
        def plan(self, question: str) -> QueryPlan:
            sql = "SELECT 1 AS net_cents"
            bad = "DELETE FROM transactions"
            return QueryPlan("total", sql if attack_evidence else bad, {}, bad)

    with pytest.raises(ValueError, match="Read-only"):
        ask(db, "test", UnsafePlanner())


def test_unsupported_number_without_evidence_is_rejected(db: Path) -> None:
    class InconsistentPlanner:
        def plan(self, question: str) -> QueryPlan:
            return QueryPlan(
                "total", "SELECT 99999 AS net_cents", {},
                "SELECT id, net_cents FROM ledger WHERE 0",
            )

    with pytest.raises(ValueError, match="does not reconcile"):
        ask(db, "test", InconsistentPlanner())


def test_partial_refund_evidence_is_visible(sample: Path) -> None:
    report = ask(sample, "京东自营店一共花了多少钱")
    assert report["results"] == [{"net_cents": 14000}]
    assert [row["amount_cents"] for row in report["witness_rows"]] == [23990, 9990]
    assert report["witness_rows"][1]["matched_expense_id"] == report["witness_rows"][0]["id"]


@pytest.mark.parametrize(
    ("question", "month"),
    [
        ("2026年12月外卖花了多少钱", "2026-12"),
        ("上个月按分类汇总支出", "2025-12"),
        ("what are my top 3 purchases this month?", "2026-01"),
        ("how much have I spent on dining in 2025-02?", "2025-02"),
    ],
)
def test_month_boundaries(question: str, month: str) -> None:
    plan = OfflinePlanner(date(2026, 1, 2)).plan(question)
    assert plan.month == month and plan.params["start"] == f"{month}-01"
    if month.endswith("-12"):
        assert plan.params["end"] == f"{int(month[:4]) + 1}-01-01"


@pytest.mark.parametrize(
    "question", ["我在上周花了多少", "how much did i spend at cafe yesterday?"]
)
def test_unrecognized_time_is_not_treated_as_merchant(db: Path, question: str) -> None:
    with pytest.raises(ValueError, match="Unsupported question"):
        ask(db, question)
