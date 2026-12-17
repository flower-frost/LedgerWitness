"""Translate platform-specific fields to a validated financial event."""

from __future__ import annotations

import re
from datetime import datetime

from ledgerwitness.models import Kind, Source, Transaction
from ledgerwitness.money import parse_cents

from .categories import classify, merchant_key

_DIRECTIONS: dict[str, Kind] = {
    **dict.fromkeys(
        ("支出", "已支出", "付款", "消费", "借", "借方", "expense", "debit", "out"), "expense"
    ),
    **dict.fromkeys(("收入", "已收入", "收款", "贷", "贷方", "income", "credit", "in"), "income"),
    **dict.fromkeys(
        ("不计收支", "不计入收支", "不计", "中性交易", "资金转移", "转账", "内部转账",
         "转出", "转入", "/", "-", "neutral", "transfer", "internal"),
        "transfer",
    ),
    **dict.fromkeys(("退款", "退回", "refund"), "refund"),
}
_UNSETTLED = (
    "关闭", "失败", "已撤销", "已取消", "等待付款", "待支付", "未支付", "交易中",
    "待付款", "已过期", "已作废", "处理中", "pending", "failed", "cancel", "closed", "void",
)
_INTERNAL = (
    "零钱提现", "余额提现", "信用卡还款", "卡间互转", "本人互转", "内部转账",
    "零钱充值", "余额充值", "储蓄卡转入余额", "internal transfer",
)


def _timestamp(value: str) -> str:
    normalized = value.replace("/", "-").replace(".", "-").replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(normalized, fmt).isoformat(sep=" ")
        except ValueError:
            continue
    raise ValueError("Invalid local transaction date or time.")


def _optional_id(token: str) -> str | None:
    token = token.strip("' ")
    return None if token in {"", "/", "-", "--"} else token


def _amount(row: dict[str, str], source: Source) -> tuple[int, Kind]:
    label = row.get("direction", "").casefold()
    if label in {"", "/", "-"} and row.get("funds", "") in _DIRECTIONS:
        label = row["funds"]
    if not label and row.get("category", "").casefold() in _DIRECTIONS:
        label = row["category"].casefold()
    if "amount" not in row:
        debit_text = row.get("debit", "")
        credit_text = row.get("credit", "")
        debit = 0 if debit_text in {"", "-", "--"} else parse_cents(debit_text)
        credit = 0 if credit_text in {"", "-", "--"} else parse_cents(credit_text)
        if bool(debit) == bool(credit):
            raise ValueError("Expected exactly one nonzero debit or credit.")
        return abs(debit or credit), "expense" if debit else "income"
    amount = parse_cents(row["amount"])
    if not label and source == "generic" and "direction" not in row:
        return abs(amount), "expense" if amount < 0 else "income"
    if label not in _DIRECTIONS:
        raise ValueError("Unknown payment direction.")
    return abs(amount), _DIRECTIONS[label]


def _declared_refund(row: dict[str, str], status: str, amount: int) -> int:
    raw = row.get("refunded", "")
    if raw not in {"", "-", "/"}:
        refund = parse_cents(raw)
        if refund:
            return refund
    if "退款" not in status and "refunded" not in status:
        return 0
    if any(word in status for word in ("退款中", "退款申请", "退款失败", "待退款")):
        return 0
    match = re.search(r"退款\s*[(：:]?\s*(¥?\s*[\d,.]+)", status)
    if match:
        return parse_cents(match[1])
    if "部分" in status or "partial" in status:
        # Do not infer a full refund from an unspecified partial repayment.
        return 0
    return amount


def normalize(row: dict[str, str], source: Source) -> Transaction | None:
    """Return a settled event or None for an explicitly cancelled or zero-value row."""
    status = row.get("status", "")
    state = f"{status} {row.get('funds', '')}".casefold().strip()
    if any(word in state.replace("退款失败", "") for word in _UNSETTLED):
        return None
    if any(word in row.get("funds", "") for word in ("未付款", "未支付", "未到账", "未收款")):
        return None
    amount, kind = _amount(row, source)
    if not amount:
        return None
    description = row.get("description", "")
    merchant = _optional_id(row.get("merchant", "")) or _optional_id(description)
    hint = row.get("category", "")
    if not merchant and kind == "transfer":
        merchant = hint or "内部转账"
    if not merchant:
        raise ValueError("Missing merchant or description.")
    purpose = " ".join((hint, description, merchant)).casefold()
    reference = _optional_id(row.get("refund_of", ""))
    refund_text = f"{purpose} {state}"
    if kind != "expense" and (
        reference or "退款" in refund_text or "退货" in refund_text or "refund" in refund_text
    ):
        if any(word in state for word in ("退款中", "退款失败", "待退款")):
            return None
        kind = "refund"
    elif kind != "refund" and any(word in purpose for word in _INTERNAL):
        kind = "transfer"
    refunded = _declared_refund(row, state, amount) if kind == "expense" else 0
    if not 0 <= refunded <= amount:
        raise ValueError("Refund exceeds original amount or is negative.")
    return Transaction(
        source=source,
        occurred_at=_timestamp(row["time"]),
        merchant=merchant,
        merchant_key=merchant_key(merchant),
        description=description,
        category="转账充值" if kind == "transfer" else classify(merchant, description, hint),
        kind=kind,
        amount_cents=amount,
        status=status,
        external_id=_optional_id(row.get("external_id", "")),
        refund_of=reference if kind == "refund" else None,
        declared_refund_cents=refunded,
    )
