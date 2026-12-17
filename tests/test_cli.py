"""Check the public interface, including Windows paths and subprocess exit codes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from conftest import EXAMPLES
from ledgerwitness.cli import app

runner = CliRunner()


def _json(db: Path, *args: str, expected: int = 0) -> dict[str, Any]:
    result = runner.invoke(app, [*args, "--db", str(db), "--format", "json"])
    assert result.exit_code == expected, (result.output, result.exception)
    assert "\x1b" not in result.output
    return json.loads(result.output)


def test_json_happy_path_and_exit_codes(tmp_path: Path) -> None:
    db = tmp_path / "本地 账单" / "个人.db"
    assert _json(db, "init")["initialized"] is True
    count = 0
    sources = (("wechat", "wechat.csv"), ("alipay", "alipay.csv"), ("generic", "bank.csv"))
    for source, name in sources:
        path = str(EXAMPLES / name)
        data = _json(db, "import", path, "--source", "auto")
        assert data["source"] == source
        assert data["total_rows"] == data["imported"] + data["ignored_rows"]
        count += data["imported"]
        repeated = _json(db, "import", path, "--source", source)
        assert repeated["duplicates"] == data["imported"]
        assert repeated["imported"] == 0
    assert count == 29
    assert _json(db, "summary", "--month", "2026-03")["net_expense_cents"] == 76450
    audit = _json(db, "audit")
    assert audit["actionable_count"] == 4
    assert audit == _json(db, "audit", "--fail-on-findings", expected=1)
    assert _json(db, "ask", "最贵的5笔消费")["witness_count"] == 6
    query = _json(db, "sql", "WITH t AS (SELECT * FROM ledger) SELECT SUM(net_cents) FROM t")
    assert query["rows"] == [[79450]] and query["row_count"] == 1


def test_no_actionable_findings(db: Path, statement: Callable[[str], Path]) -> None:
    assert _json(db, "audit", "--fail-on-findings")["finding_count"] == 0
    file = statement("date,merchant,amount,direction\n2026-01-01,零钱提现,30,transfer\n")
    _json(db, "import", str(file))
    report = _json(db, "audit", "--fail-on-findings")
    assert report["actionable_count"] == 0 and report["finding_count"] == 1


@pytest.mark.parametrize(
    "sql",
    [
        "DROP TABLE transactions", "DELETE FROM transactions",
        "INSERT INTO transactions(id) VALUES(999)", "UPDATE transactions SET amount_cents=0",
        "ATTACH DATABASE ':memory:' AS other", "SELECT 1; DROP TABLE transactions",
        "WITH t AS (SELECT 1) DELETE FROM transactions", "PRAGMA user_version", "SELECT FROM",
    ],
)
def test_invalid_cli_sql_cannot_change_data(db: Path, sql: str) -> None:
    _json(db, "import", str(EXAMPLES / "bank.csv"))
    before = db.read_bytes()
    error = _json(db, "sql", sql, expected=2)
    assert error["error"]
    assert db.read_bytes() == before
    assert _json(db, "sql", "SELECT COUNT(*) FROM transactions")["rows"] == [[6]]


@pytest.mark.parametrize(
    "args",
    [
        ("import", "no-such-file.csv"), ("import", "bad.tar"),
        ("summary", "--month", "2026-13"), ("summary", "--month", "2026-2"),
        ("audit", "--window-minutes", "0"), ("audit", "--month", "0000-12"),
        ("ask", "tomorrow's weather"), ("ask", "top 999 expenses"),
        ("import", "test.csv", "--source", "unknown"),
    ],
)
def test_input_errors_return_two(db: Path, args: tuple[str, ...]) -> None:
    assert _json(db, *args, expected=2)["error"]


def test_invalid_csv_and_options(db: Path, statement: Callable[[str], Path]) -> None:
    path = statement("date,merchant,amount\n2026-02-30,merchant,1.005\n")
    assert "line 2" in _json(db, "import", str(path), expected=2)["error"]
    for args in (["summary", "--format", "xml"], ["audit", "--month"], ["import"]):
        assert runner.invoke(app, args).exit_code == 2


def test_environment_override_and_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LEDGERWITNESS_DB", raising=False)
    assert runner.invoke(app, ["init"]).exit_code == 0
    assert (tmp_path / "ledgerwitness.db").is_file()
    monkeypatch.setenv("LEDGERWITNESS_DB", "custom.db")
    assert runner.invoke(app, ["init"]).exit_code == 0
    assert (tmp_path / "custom.db").is_file()
    assert _json(tmp_path / "specific.db", "init")["initialized"] is True
    assert (tmp_path / "specific.db").is_file()


def test_json_blob_and_duplicate_sql_columns(db: Path) -> None:
    data = _json(db, "sql", "SELECT X'FE00' AS a, 1 AS a, 1e999 AS a")
    assert data["columns"] == ["a", "a", "a"]
    assert data["rows"] == [[{"hex": "fe00"}, 1, "inf"]]


def test_subprocess_utf8_and_exit_contract(sample: Path) -> None:
    def invoke(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "ledgerwitness", *args, "--db", str(sample)],
            env={**os.environ, "PYTHONUTF8": "1", "NO_COLOR": "1"},
            text=True, encoding="utf-8", capture_output=True, timeout=30, check=False,
        )

    result = invoke("ask", "2026-03 吃饭花了多少钱")
    assert result.returncode == 0 and not result.stderr
    for term in ("¥367.80", "SQL", "Witness rows", "学苑食堂"):
        assert term in result.stdout
    assert invoke("audit", "--fail-on-findings").returncode == 1
    blocked = invoke("sql", "DELETE FROM transactions")
    assert blocked.returncode == 2 and "Read-only" in blocked.stderr
    assert "Traceback" not in blocked.stderr
