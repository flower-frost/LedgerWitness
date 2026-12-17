"""Reconciliation, calendar boundaries and evidence for every deterministic rule."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from conftest import EXAMPLES
from ledgerwitness.audit.engine import run_audit
from ledgerwitness.storage.imports import import_file
from ledgerwitness.storage.reports import summary
from ledgerwitness.storage.sandbox import execute_readonly

type Writer = Callable[[str], Path]
HEADER = "date,merchant,amount,direction,transaction_id,refund_of,status\n"


def test_empty_ledger_and_header_only(db: Path, statement: Writer) -> None:
    result = import_file(db, statement(HEADER))
    assert result.total_rows == result.imported == 0
    assert run_audit(db) == []
    report = summary(db)
    assert report["net_expense_cents"] == report["income_cents"] == 0
    assert report["categories"] == report["top_merchants"] == []


def test_independent_sample_oracle(sample: Path) -> None:
    report = summary(sample, "2026-03")
    assert report["transaction_count"] == 27
    assert report["gross_expense_cents"] == 92430
    assert report["refunded_cents"] == 15980
    assert report["net_expense_cents"] == 76450
    assert report["income_cents"] == 460000
    assert report["excluded_transfer_cents"] == 190000
    assert report["unmatched_refund_cents"] == 0
    assert report["top_merchants"][0]["merchant"] == "松花江火锅"
    assert report["categories"][0] == {"category": "餐饮美食", "net_cents": 36780, "payments": 8}
    assert sum(row["net_cents"] for row in report["categories"]) == 76450
    assert summary(sample)["net_expense_cents"] == 79450
    assert len(report["witness_tx_ids"]) == 27
    for sql in report["sql"].values():
        assert execute_readonly(sample, sql, report["params"]).rows


def test_transfer_and_neutral_excluded(db: Path, statement: Writer) -> None:
    path = statement(
        HEADER + "2026-02-01,零钱提现,300,支出,T1,,\n"
        "2026-02-02,余额充值,300,不计收支,T2,,\n"
        "2026-02-03,家庭转账,75,支出,T3,,\n"
    )
    assert import_file(db, path).transfers == 2
    report = summary(db)
    assert report["net_expense_cents"] == 7500
    assert report["excluded_transfer_cents"] == 60000
    assert [f.rule for f in run_audit(db)] == ["transfer", "transfer"]


@pytest.mark.parametrize("refund_first", [True, False])
def test_matching_partial_credits_across_months(
    db: Path, statement: Writer, refund_first: bool
) -> None:
    purchase = statement(HEADER + "2026-01-31,书店,120,expense,E,,已部分退款(¥20.00)\n")
    credits = statement(
        HEADER + "2026-02-01,平台,20,refund,R1,E,\n2026-02-02,平台,30,refund,R2,E,\n"
    )
    for path in ((credits, purchase) if refund_first else (purchase, credits)):
        import_file(db, path)
    jan = summary(db, "2026-01")
    assert (jan["refunded_cents"], jan["net_expense_cents"]) == (5000, 7000)
    assert len(jan["witness_tx_ids"]) == 3
    assert summary(db, "2026-02")["income_cents"] == 0
    (finding,) = run_audit(db)
    assert finding.rule == "refund" and len(finding.witness_tx_ids) == 3
    assert finding.amount_cents == 5000


def test_unreferenced_refund_requires_unique_recent_match(db: Path, statement: Writer) -> None:
    orders = (
        "2026-01-01,A,12,expense,X,,\n2026-01-02,A,12,expense,Y,,\n"
        "2026-01-03,A,12,refund,R,,\n2026-01-02,B,13,expense,Z,,\n"
        "2026-01-04,B,13,refund,S,,\n2026-01-01,C,1,expense,Q,,\n"
        "2026-05-01,C,1,refund,T,,\n"
    )
    import_file(db, statement(HEADER + orders))
    report = summary(db)
    assert report["refunded_cents"] == 1300
    assert report["unmatched_refund_cents"] == 1300
    assert report["net_expense_cents"] == 2500
    assert report["income_cents"] == 0


def test_duplicate_boundary_and_refunded_rows(db: Path, statement: Writer) -> None:
    data = (
        "2026-01-01 12:00:00,Cafe,9,expense,X,,ok\n"
        "2026-01-01 12:01:00,Cafe,9,expense,R,,refunded\n"
        "2026-01-01 12:10:00,CA FE,9,expense,Y,,ok\n"
        "2026-01-01 12:20:01,Cafe,9,expense,Z,,ok\n"
        "2026-01-01 12:20:05,Cafe,10,expense,M,,ok\n"
        "2026-01-01 12:20:07,Other,9,expense,N,,ok\n"
    )
    import_file(db, statement(HEADER + data))
    dupes = [f for f in run_audit(db) if f.rule == "duplicate"]
    assert len(dupes) == 1 and dupes[0].witness_tx_ids == (1, 3)
    assert dupes[0].details["seconds_apart"] == 600
    assert not any(f.rule == "duplicate" for f in run_audit(db, window_minutes=9))


def test_explicit_refund_removes_false_duplicate(db: Path, statement: Writer) -> None:
    data = (
        "2026-03-01 09:00,Food,10,expense,W1,,ok\n"
        "2026-03-01 09:01,Food,10,expense,W2,,ok\n"
        "2026-03-01 09:03,Food,10,refund,R,W2,ok\n"
    )
    import_file(db, statement(HEADER + data))
    (refund,) = run_audit(db)
    assert refund.rule == "refund" and refund.witness_tx_ids == (2, 3)


@pytest.mark.parametrize(
    ("period", "dates"),
    [
        ("weekly", ("2026-01-01", "2026-01-09", "2026-01-15")),
        ("monthly", ("2026-01-31", "2026-02-28", "2026-03-31")),
        ("quarterly", ("2025-11-30", "2026-02-28", "2026-05-31")),
        ("yearly", ("2024-02-29", "2025-02-28", "2026-03-01")),
    ],
)
def test_calendar_subscriptions_and_hikes(
    db: Path, statement: Writer, period: str, dates: tuple[str, str, str]
) -> None:
    data = "".join(
        f"{day},Example Music,{price},expense,T{i},,ok\n"
        for i, (day, price) in enumerate(zip(dates, (10, 10, 14), strict=True))
    )
    import_file(db, statement(HEADER + data))
    findings = run_audit(db)
    assert {f.rule for f in findings} == {"recurring", "price_hike"}
    assert all(f.details["period"] == period and f.witness_tx_ids == (1, 2, 3) for f in findings)
    hike = next(f for f in findings if f.rule == "price_hike")
    assert hike.amount_cents == 400 and hike.details["new_cents"] == 1400


def test_no_subscription_on_irregular_or_too_short_history(db: Path, statement: Writer) -> None:
    data = (
        "2026-01-01,A,10,expense,1,,\n2026-02-01,A,10,expense,2,,\n"
        "2026-03-20,A,10,expense,3,,\n2026-01-01,B,8,expense,4,,\n"
        "2026-02-01,B,8,expense,5,,\n"
    )
    import_file(db, statement(HEADER + data))
    assert run_audit(db) == []


def test_outliers_require_history_and_robust_deviation(db: Path, statement: Writer) -> None:
    rows = "".join(
        f"2026-01-{i:02},食堂{i},{value},expense,{i},,\n"
        for i, value in enumerate((10, 10, 11, 100, 10, 12, 180), start=1)
    )
    import_file(db, statement(HEADER + rows))
    (finding,) = run_audit(db)
    assert finding.rule == "outlier"
    assert finding.witness_tx_ids == tuple(range(1, 8))
    assert finding.details["median_cents"] == 1000
    assert finding.details["sample_size"] == 6


def test_history_month_filter_and_determinism(sample: Path) -> None:
    first = run_audit(sample, "2026-03")
    assert first == run_audit(sample, "2026-03")
    rules = [f.rule for f in first]
    assert sorted(rules) == sorted(
        ["duplicate", "price_hike", "recurring", "refund", "refund", "outlier",
         "transfer", "transfer", "transfer"]
    )
    assert run_audit(sample, "2026-02") == []
    assert execute_readonly(sample, "SELECT count(*) FROM audit_runs").rows == ((3,),)
    before = summary(sample)
    for name in ("wechat.csv", "alipay.csv", "bank.csv"):
        assert import_file(sample, EXAMPLES / name).imported == 0
    assert before == summary(sample)
    assert first == run_audit(sample, "2026-03")
