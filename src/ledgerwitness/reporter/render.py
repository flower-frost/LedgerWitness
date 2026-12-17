"""Present the same values in Rich or JSON. Never evaluate user text as markup."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable, Iterable, Sequence
from typing import Any

import typer
from rich import box
from rich.console import Console
from rich.table import Table
from rich.text import Text

from ledgerwitness.money import format_cents

type Payload = dict[str, Any]


def _safe(value: object) -> str:
    return re.sub(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", "", str(value))


def _value(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"hex": value.hex()}
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def _table(
    console: Console,
    title: str,
    columns: Sequence[str],
    rows: Iterable[Sequence[object]],
) -> None:
    table = Table(
        title=title, header_style="bold cyan", box=box.SIMPLE, show_lines=False,
        padding=(0, 1), title_justify="left",
    )
    for name in columns:
        table.add_column(Text(_safe(name)), overflow="fold")
    for row in rows:
        table.add_row(*(Text(_safe(value)) for value in row))
    console.print(table)


def render(data: Payload, output: str, report: Callable[[Console, Payload], None]) -> None:
    """Serialize once in JSON mode, without ANSI, wrapping or extra status lines."""
    if output == "json":
        typer.echo(json.dumps(data, ensure_ascii=False, allow_nan=False))
    else:
        report(Console(markup=False, highlight=False, emoji=False), data)


def initialized(console: Console, data: Payload) -> None:
    console.print(f"Ledger ready  {_safe(data['db'])}", style="bold green")


def imported(console: Console, data: Payload) -> None:
    labels = {
        "total_rows": "Total rows · 明细行",
        "imported": "Imported · 新增",
        "updated": "Updated · 更新",
        "duplicates": "Duplicates skipped · 重复跳过",
        "ignored_rows": "Ignored · 未结算或零金额",
        "transfers": "Transfers · 转账",
        "refunds": "Refund rows or flags · 退款相关",
    }
    _table(
        console, f"Import · {data['source']}", ["Metric", "Rows"],
        [(label, data[key]) for key, label in labels.items()],
    )


def _sql(console: Console, sql: str, params: Payload, title: str = "SQL") -> None:
    console.print(title, style="bold cyan")
    console.print(_safe(sql), soft_wrap=True)
    if params:
        console.print(json.dumps(params, ensure_ascii=False), soft_wrap=True)


def summarized(console: Console, data: Payload) -> None:
    console.print(
        f"Summary · {data['month'] or 'all months'} · {data['transaction_count']} records",
        style="bold cyan",
    )
    labels = {
        "net_expense_cents": "Net spending · 净支出",
        "income_cents": "Income · 总收入",
        "gross_expense_cents": "Gross purchases · 消费原额",
        "refunded_cents": "Refunds applied · 已冲销",
        "excluded_transfer_cents": "Transfers excluded · 排除自转",
        "unmatched_refund_cents": "Unmatched credits · 待核对退款",
    }
    _table(
        console, "Ledger", ["Metric", "CNY"],
        [(label, format_cents(data[key])) for key, label in labels.items()],
    )
    for key, label in (("categories", "category"), ("top_merchants", "merchant")):
        _table(console, key.replace("_", " ").title(), [label, "Payments", "Net"], [
            (row[label], row["payments"], format_cents(row["net_cents"])) for row in data[key]
        ])
    console.print(f"Witness IDs ({len(data['witness_tx_ids'])})  {data['witness_tx_ids']}")
    for name, sql in data["sql"].items():
        _sql(console, sql, data["params"], f"SQL · {name}")


def audited(console: Console, data: Payload) -> None:
    console.print(
        f"Audit · {data['finding_count']} findings · {data['actionable_count']} need review",
        style="bold cyan",
    )
    for row in data["findings"]:
        style = {"high": "bold red", "medium": "yellow", "info": "cyan"}[row["severity"]]
        console.print(
            f"{row['severity'].upper()}  {row['rule']}  {_safe(row['merchant'])}  "
            f"{format_cents(row['amount_cents'])}", style=style,
        )
        console.print(f"  {_safe(row['reason'])}")
        console.print(f"  witness_tx_ids  {list(row['witness_tx_ids'])}")
    _sql(console, data["sql"], {})


def sql_payload(data: Payload) -> Payload:
    """Keep arbitrary SELECT results valid JSON, including BLOB and infinite values."""
    data["rows"] = [[_value(value) for value in row] for row in data["rows"]]
    return {**data, "row_count": len(data["rows"])}


def selected(console: Console, data: Payload) -> None:
    _table(console, f"Result · {data['row_count']} rows", data["columns"], data["rows"])


def answered(console: Console, data: Payload) -> None:
    console.print("Answer · 结论", style="bold green")
    if data["month"]:
        console.print(data["month"], style="cyan")
    console.print(_safe(data["answer"]))
    _sql(console, data["sql"], data["params"])
    if data["witness_sql"]:
        _sql(console, data["witness_sql"], data["params"], "Witness SQL")
    else:
        console.print(f"Audit rule  {data['intent']} · {data['month'] or 'all months'}")
    _table(
        console, f"Witness rows · 逐笔证据 ({data['witness_count']})",
        ["ID", "Time", "Merchant", "Kind", "Amount", "Net"],
        [(row["id"], row["occurred_at"], row["merchant"], row["kind"],
          format_cents(row["amount_cents"]), format_cents(row["net_cents"]))
         for row in data["witness_rows"]],
    )
