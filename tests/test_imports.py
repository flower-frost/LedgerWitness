"""Real exports, strict money parsing and identity across overlapping files."""

from __future__ import annotations

import codecs
import sqlite3
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from conftest import EXAMPLES
from ledgerwitness.importers import parse_statement
from ledgerwitness.importers.categories import CATEGORIES, classify
from ledgerwitness.money import format_cents, parse_cents
from ledgerwitness.storage.database import database, initialize
from ledgerwitness.storage.imports import import_file
from ledgerwitness.storage.reports import summary
from ledgerwitness.storage.sandbox import execute_readonly

type Writer = Callable[[str], Path]
HEADER = "date,merchant,amount,direction,transaction_id,status\n"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("￥0.10", 10), ("¥0.2", 20), (" 1,234.50元 ", 123450),
        ("-¥1.08", -108), ("¥-1", -100), ("＋１２.０３", 1203), ("0", 0),
    ],
)
def test_exact_cents(value: str, expected: int) -> None:
    assert parse_cents(value) == expected
    assert parse_cents(format_cents(expected)) == expected
    assert parse_cents("0.1") + parse_cents("0.2") == 30
    assert format_cents(12345) == "¥123.45"


@pytest.mark.parametrize(
    "value", ["", "1e2", "12.343", "1,2", "NaN", "Infinity", "--1", "-¥-2", "9" * 32]
)
def test_reject_ambiguous_amount(value: str) -> None:
    with pytest.raises(ValueError):
        parse_cents(value)


def test_wechat_bom_and_preamble() -> None:
    path = EXAMPLES / "wechat.csv"
    assert path.read_bytes().startswith(codecs.BOM_UTF8)
    bill = parse_statement(path)
    assert (bill.source, len(bill.transactions)) == ("wechat", 15)
    first, second, *rest = bill.transactions
    assert first.external_id == "WX001"
    assert first.amount_cents == 1500
    assert first.merchant_key == second.merchant_key
    assert rest[8].kind == "transfer"
    assert rest[10].declared_refund_cents == 5990
    assert rest[11].kind == "refund"


def test_gbk_alipay_with_header_and_neutral_row() -> None:
    path = EXAMPLES / "alipay.csv"
    assert "支付宝" in path.read_bytes().decode("gbk")
    bill = parse_statement(path)
    assert (bill.source, len(bill.transactions), bill.ignored_rows) == ("alipay", 8, 1)
    assert bill.transactions[0].kind == "income"
    assert bill.transactions[4].kind == "transfer"
    assert bill.transactions[5].category == "日用购物"


def test_backwards_compatible_alipay(statement: Writer) -> None:
    path = statement(
        "支付宝交易记录明细查询\n"
        "交易号,交易创建时间,付款时间,交易对方,商品名称,金额（元）,"
        "收/支,交易状态,成功退款（元）,资金状态\n"
        "A01,2026/01/02 3:04,2026/01/03 03:06,便利店,茶,23.56,支出,交易成功,3.20,已支出\n"
        "----------------\n共1笔\n"
    )
    (tx,) = parse_statement(path).transactions
    assert tx.occurred_at == "2026-01-02 03:04:00"
    assert tx.declared_refund_cents == 320


def test_auto_bank_and_quoted_description() -> None:
    bill = parse_statement(EXAMPLES / "bank.csv")
    assert bill.source == "generic"
    assert bill.transactions[0].amount_cents == 280_000
    assert bill.transactions[1].description == "键盘,鼠标"
    assert bill.transactions[2].refund_of == "B002"


def test_signed_and_split_bank_amounts(db: Path, statement: Writer) -> None:
    import_file(db, statement("date,merchant,amount\n20260301,早餐,-0.10\n20260302,工资,2\n"))
    import_file(db, statement("交易日期,摘要,支出金额,收入金额\n2026/03/02,餐厅,0.20,\n"))
    report = summary(db)
    assert (report["income_cents"], report["net_expense_cents"]) == (200, 30)
    assert execute_readonly(db, "SELECT DISTINCT typeof(amount_cents) FROM transactions").rows == (
        ("integer",),
    )


def test_all_categories() -> None:
    merchants = ["音乐会员", "食堂", "地铁", "书店", "医院", "影院", "话费充值", "超市", "未知"]
    assert {classify(name, "") for name in merchants} == set(CATEGORIES)


@pytest.mark.parametrize(
    "content",
    [
        "", "date,merchant\n2026-01-01,coffee\n", "date,merchant,amount\nbogus,cafe,2\n",
        "date,merchant,amount\n2026-01-01,,2\n", "date,merchant,amount\n2026-01-01,x\n",
        'date,merchant,amount\n2026-01-01,"oops,3\n',
        "date,merchant,amount\n2026-01-01,x,1,000\n",
        "date,merchant,amount,amount\n2026-01-01,x,2,3\n",
        "date,merchant,debit,credit\n2026-01-01,x,2,3\n",
        "date,merchant,direction,amount\n2026-01-01,x,unknown,2\n", "a\0b",
    ],
)
def test_malformed_csv_is_rejected(content: str, statement: Writer) -> None:
    with pytest.raises(ValueError):
        parse_statement(statement(content))


def test_invalid_row_is_atomic(db: Path, statement: Writer) -> None:
    path = statement(
        HEADER + "2026-03-01,A,1,expense,1,ok\n2026-03-02,B,0.001,expense,2,ok\n"
    )
    with pytest.raises(ValueError, match="line 3"):
        import_file(db, path)
    assert summary(db)["transaction_count"] == 0
    assert execute_readonly(db, "SELECT count(*) FROM import_batches").rows == ((0,),)


def test_repeated_and_overlapping_files(db: Path, statement: Writer) -> None:
    row = "2026-03-01,Store,1.00,expense,A1,ok\n"
    path = statement(HEADER + row)
    assert import_file(db, path).imported == 1
    for _ in range(3):
        report = import_file(db, path)
        assert report.imported == 0 and report.duplicates == 1
    overlap = statement(HEADER + row.replace("Store", " STORE ") + row.replace("A1", "A2"))
    result = import_file(db, overlap)
    assert (result.duplicates, result.imported) == (1, 1)
    assert summary(db)["net_expense_cents"] == 200
    assert execute_readonly(db, "SELECT count(*) FROM import_batches").rows == ((2,),)


def test_no_id_keeps_multiplicity(db: Path, statement: Writer) -> None:
    row = "2026-01-01,Bookshop,42.10,expense,,ok\n"
    path = statement(HEADER + row * 2)
    assert import_file(db, path).imported == 2
    assert import_file(db, path).duplicates == 2
    assert import_file(db, statement(HEADER + row.replace("42.10", "42.1"))).duplicates == 1


def test_id_conflict_rolls_back_all_writes(db: Path, statement: Writer) -> None:
    import_file(db, statement(HEADER + "2026-01-01,Cafe,10,expense,X,ok\n"))
    conflict = statement(
        HEADER + "2026-01-02,Cafe,10,expense,Y,ok\n2026-01-01,Cafe,11,expense,X,ok\n"
    )
    with pytest.raises(ValueError, match="rolled back"):
        import_file(db, conflict)
    assert summary(db)["transaction_count"] == 1
    assert execute_readonly(db, "SELECT count(*) FROM import_batches").rows == ((1,),)


def test_later_refund_status_is_monotonic(db: Path, statement: Writer) -> None:
    entry = "2026-01-01,书店,66,expense,W1,"
    import_file(db, statement(HEADER + entry + "支付成功\n"))
    result = import_file(db, statement(HEADER + entry + "已部分退款(¥6.01)\n"))
    assert result.updated == 1
    assert summary(db)["net_expense_cents"] == 5999
    import_file(db, statement(HEADER + entry + "已退款\n"))
    import_file(db, statement(HEADER + entry + "成功\n"))
    assert summary(db)["net_expense_cents"] == 0


def test_database_guards_and_cleanup(tmp_path: Path, db: Path) -> None:
    foreign = tmp_path / "other.db"
    with closing(sqlite3.connect(foreign)) as conn:
        conn.execute("CREATE TABLE valuable(id INTEGER)")
    with pytest.raises(ValueError):
        initialize(foreign)
    with database(db, write=True) as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")
    db.rename(tmp_path / "closed.db")


def test_split_bank_date_and_clock_preserve_window(db: Path, statement: Writer) -> None:
    raw = (
        "交易日期,交易时间,交易对方,借方金额,贷方金额,流水号\n"
        "2026/02/11,09:04:00,小店,9.99,-,001\n"
        "2026/02/11,12:34:56,学生津贴,--,123.45,002\n"
    )
    path = statement(raw)
    assert import_file(db, path).source == "generic"
    data = execute_readonly(db, "SELECT occurred_at, kind, amount_cents FROM ledger ORDER BY id")
    assert data.rows == (
        ("2026-02-11 09:04:00", "expense", 999),
        ("2026-02-11 12:34:56", "income", 12345),
    )


def test_alipay_uses_funds_status_when_direction_is_neutral(statement: Writer) -> None:
    path = statement(
        "支付宝交易记录\n交易时间,交易对方,金额,收/支,资金状态,交易号\n"
        "2026-03-20,图书店,78.00,/,已支出,A01\n"
        "2026-03-20,图书店,10.00,收入,未收款,A02\n"
    )
    bill = parse_statement(path, "alipay")
    assert bill.ignored_rows == 1
    assert bill.transactions[0].kind == "expense"


def test_parallel_imports_do_not_double_charge(db: Path) -> None:
    def load() -> int:
        return import_file(db, EXAMPLES / "wechat.csv").imported

    with ThreadPoolExecutor(max_workers=3) as pool:
        workers = [pool.submit(load) for _ in range(3)]
        assert sorted(worker.result(timeout=20) for worker in workers) == [0, 0, 15]
    with database(db) as conn:
        assert conn.execute("SELECT count(*) FROM transactions").fetchone()[0] == 15
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def test_different_sources_can_reuse_the_same_order_id(db: Path, statement: Writer) -> None:
    csv = statement(HEADER + "2026-03-20,学苑食堂,8.00,expense,001,ok\n")
    for provider in ("wechat", "alipay", "generic"):
        assert import_file(db, csv, provider).imported == 1
    assert summary(db)["transaction_count"] == 3


def test_header_mismatch_cannot_be_forced_into_other_platform() -> None:
    with pytest.raises(ValueError, match="source"):
        parse_statement(EXAMPLES / "wechat.csv", "alipay")
