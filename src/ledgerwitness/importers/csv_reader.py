"""Locate a real header inside a statement, decode and validate every record."""

from __future__ import annotations

import csv
import hashlib
import io
import re
from pathlib import Path
from typing import cast

from ledgerwitness.models import Source, Statement, Transaction

from .categories import clean
from .normalize import normalize

# Ordered aliases resolve legacy Alipay exports that include several timestamps.
_ALIASES = {
    "time": (
        "交易时间", "交易日期", "交易日期时间", "交易创建时间", "记账日期", "入账日期",
        "时间", "日期", "occurred_at", "transaction_time", "transaction_date",
        "datetime", "timestamp", "date", "time",
    ),
    "clock": ("交易时刻", "交易钟点", "clock"),
    "merchant": (
        "交易对方", "交易对手", "对方户名", "对方名称", "商户名称", "商户", "商家名称",
        "商家", "收款方", "merchant", "payee", "counterparty", "vendor",
    ),
    "description": (
        "商品说明", "商品名称", "商品", "交易说明", "交易摘要", "摘要", "描述",
        "用途", "description", "memo", "item", "summary", "备注", "note",
    ),
    "category": ("交易分类", "分类", "类别", "category", "交易类型"),
    "direction": (
        "收/支", "收支", "收支类型", "收支方向", "交易方向", "借贷标志", "借贷方向",
        "借/贷", "direction", "kind", "flow", "type", "类型",
    ),
    "amount": ("金额", "交易金额", "发生额", "人民币金额", "amount", "amount_cny"),
    "debit": ("支出", "支出金额", "借方金额", "借方发生额", "debit", "expense"),
    "credit": ("收入", "收入金额", "贷方金额", "贷方发生额", "credit", "income"),
    "status": ("当前状态", "交易状态", "状态", "status"),
    "funds": ("资金状态",),
    "external_id": (
        "交易单号", "交易订单号", "交易号", "交易流水号", "流水号", "订单号", "交易编号",
        "transaction_id", "external_id", "order_id", "id", "reference",
    ),
    "refund_of": ("原交易单号", "原交易订单号", "原交易号", "原订单号", "refund_of", "original_id"),
    "refunded": ("成功退款", "已退款金额", "退款金额", "refunded_amount"),
}


def _decode(raw: bytes) -> str:
    if b"\x00" not in raw:
        for encoding in ("utf-8-sig", "gb18030"):
            try:
                return raw.decode(encoding)
            except UnicodeDecodeError:
                continue
    raise ValueError("Unsupported encoding or binary file. Export UTF-8 or GBK CSV.")


def _heading(cell: str) -> str:
    label = clean(cell).strip().casefold().replace(" ", "")
    return re.sub(r"\((?:人民币|元|人民币元|cny)\)$", "", label)


def _mapping(names: list[str]) -> dict[str, int]:
    columns = {
        key: names.index(alias)
        for key, aliases in _ALIASES.items()
        if (alias := next((a for a in aliases if a in names), None)) is not None
    }
    # Some bank exports split the calendar date and clock across adjacent columns.
    for day, clock in (("交易日期", "交易时间"), ("日期", "时间"), ("date", "time")):
        if day in names and clock in names:
            columns["time"] = names.index(day)
            columns["clock"] = names.index(clock)
            break
    return columns


def _detect(names: list[str], prefix: str) -> Source:
    if "微信支付" in prefix:
        return "wechat"
    if "支付宝" in prefix:
        return "alipay"
    if "收/支" in names or "收支" in names or "资金状态" in names:
        if {"当前状态", "商户单号", "交易单号"} & set(names):
            return "wechat"
        if {"交易订单号", "交易号", "资金状态", "商家订单号", "商品说明"} & set(names):
            return "alipay"
    return "generic"


def _header(stream: io.StringIO, requested: str) -> tuple[Source, dict[str, int], int, int]:
    prefix: list[str] = []
    for number, line in enumerate(stream, 1):
        try:
            names = [_heading(c) for c in next(csv.reader([line], strict=True))]
        except csv.Error:
            continue
        columns = _mapping(names)
        if (
            "time" not in columns
            or not ({"merchant", "description"} & columns.keys())
            or not ({"amount", "debit", "credit"} & columns.keys())
        ):
            prefix.append(line)
            continue
        if any(names.count(names[i]) > 1 for i in columns.values()):
            raise ValueError(f"Ambiguous column at line {number}.")
        source = _detect(names, "".join(prefix))
        if requested != "auto":
            if source != "generic" and requested not in (source, "generic"):
                raise ValueError("Header does not match --source.")
            source = cast(Source, requested)
        if source != "generic" and not {"direction", "funds"} & columns.keys():
            raise ValueError("Missing 收/支 or 资金状态 column.")
        return source, columns, len(names), number
    raise ValueError("No supported CSV header. Expected date, merchant and amount columns.")


def parse_statement(path: Path, source: str = "auto") -> Statement:
    """Read UTF-8/GBK exports, ignoring metadata and rejecting malformed data rows."""
    if source not in {"auto", "wechat", "alipay", "generic"}:
        raise ValueError("Unknown source. Use auto, wechat, alipay or generic.")
    if path.suffix.lower() != ".csv":
        raise ValueError("Expected a .csv statement.")
    raw = path.read_bytes()
    stream = io.StringIO(_decode(raw), newline="")
    detected, columns, width, header_line = _header(stream, source)
    reader = csv.reader(stream, strict=True)
    items: list[Transaction] = []
    ignored = 0
    try:
        for fields in reader:
            if not any(c.strip() for c in fields):
                continue
            first = clean(fields[0])
            if first.startswith(("--------", "========", "导出时间:", "共计:")):
                break
            if len(fields) <= max(columns.values()) or any(s.strip() for s in fields[width:]):
                raise ValueError("Unexpected number of CSV fields.")
            row = {key: clean(fields[i]) for key, i in columns.items()}
            if row.get("clock"):
                row["time"] += " " + row["clock"]
            tx = normalize(row, detected)
            if tx is None:
                ignored += 1
            else:
                items.append(tx)
    except (ValueError, csv.Error) as exc:
        raise ValueError(f"CSV line {header_line + reader.line_num}: {exc}") from exc
    return Statement(detected, hashlib.sha256(raw).hexdigest(), tuple(items), ignored)
