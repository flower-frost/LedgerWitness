"""A constrained Chinese/English grammar compiled into bound SQL templates."""

from __future__ import annotations

import re
from datetime import date, timedelta

from ledgerwitness.audit.evidence import EVENT_SQL
from ledgerwitness.importers.categories import CATEGORIES, clean, merchant_key
from ledgerwitness.period import month_bounds, validate_month
from ledgerwitness.storage.reports import RANGE, witness_sql

from .planner import Intent, QueryPlan

_EXAMPLES = (
    "无法识别这个问题。试试“2026-03 吃饭花了多少钱”“最贵的5笔消费”"
    "或“有哪些自动续费”。 Unsupported question. Try 'spending by category' "
    "or 'duplicate charges'."
)
_MONTH = re.compile(
    r"(?<!\d)(?:\d{4}[-/年]\d{1,2}月?|\d{1,2}月)(?!\d)|本月|这个月|上个月|上月|"
    r"\b(?:this|last) month\b"
)
_CATEGORIES = {
    "餐饮美食": "吃饭 餐饮 美食 饭钱 外卖 伙食 food dining meals restaurants",
    "交通出行": "交通 出行 打车 transport transportation travel transit",
    "日用购物": "购物 日用 shopping groceries",
    "数字订阅": "订阅 会员 subscriptions",
    "学习办公": "学习 办公 教育 education books",
    "医疗健康": "医疗 健康 healthcare health",
    "娱乐休闲": "娱乐 休闲 entertainment",
    "转账充值": "充值 transfers",
    "其他": "other",
}
_ALIASES = {term: key for key, words in _CATEGORIES.items() for term in words.split()}
_ALIASES.update({category: category for category in CATEGORIES})
_QUESTIONS: dict[Intent, str] = {
    "categories": (
        r"按(?:分类|类别)(?:汇总|统计|查看)?(?:支出|消费|花费)|按分类汇总|"
        r"(?:各|按)?(?:分类|类别)(?:支出|消费)(?:排行|汇总|统计)?|"
        r"(?:spending|expenses?|spend)(?: breakdown)? by categor(?:y|ies)|category breakdown"
    ),
    "trend": (
        r"(?:每月|月度|按月)(?:消费|支出)(?:趋势|汇总|统计)?|"
        r"monthly (?:spending|expenses?|spend)(?: trends?)?|monthly trends?|"
        r"(?:spending|expenses) by month"
    ),
    "recurring": (
        r"(?:我)?(?:有哪些|有什么|有没有|查看)?(?:自动续费|周期性扣款|订阅|自动扣费)"
        r"(?:项目|服务|记录|的订阅)?|"
        r"(?:what are (?:my )?|list (?:my )?)?(?:recurring (?:charges|payments|subscriptions)"
        r"|subscriptions|auto-renewals)"
    ),
    "duplicates": (
        r"(?:我)?(?:有没有|有哪些|有无|查看|有)?(?:疑似)?重复(?:扣款|扣费|消费|支付)(?:吗)?|"
        r"(?:are there (?:any )?|any |find )?duplicate (?:charges|payments|transactions)"
    ),
}
_TOP = re.compile(
    r"(?:最贵的?|金额最高的?|最大(?:的)?|前)\s*(\d{1,3})\s*笔(?:消费|支出|交易)?|"
    r"top\s*(\d{1,3})\s*(?:expenses?|purchases?|transactions?|charges|spending)|"
    r"(\d{1,3}) most expensive (?:purchases|expenses|transactions)"
)
_SPEND = r"(?:花了多少(?:钱)?|花费(?:了)?多少(?:钱)?|消费(?:了)?多少(?:钱)?|支出(?:了)?多少(?:钱)?)"


def _period(text: str, today: date) -> tuple[str, str | None]:
    matches = list(_MONTH.finditer(text))
    if not matches:
        return text, None
    if len(matches) > 1:
        raise ValueError(_EXAMPLES)
    match = matches[0]
    token = match[0]
    if token in {"本月", "这个月", "this month"}:
        month = today.isoformat()[:7]
    elif token in {"上月", "上个月", "last month"}:
        month = (today.replace(day=1) - timedelta(days=1)).isoformat()[:7]
    else:
        parts = re.findall(r"\d+", token)
        year = int(parts[0]) if len(parts) == 2 else today.year
        month = f"{year:04d}-{int(parts[-1]):02d}"
    validate_month(month)
    left = re.sub(r"\b(?:in|for|during)\s*$", "", text[:match.start()])
    right = text[match.end():].lstrip(" 的,")
    return clean(f"{left} {right}"), month


def _subject(text: str) -> tuple[str, str]:
    """Return a trusted filter name and an untrusted value for parameter binding."""
    compact = text.replace(" ", "")
    if (
        re.fullmatch(rf"(?:我)?(?:总共|一共)?{_SPEND}|(?:总|净)?(?:支出|消费)", compact)
        or re.fullmatch(r"how much did i spend|(?:total |net )?(?:expenses|spending)", text)
    ):
        return "", ""
    match = re.fullmatch(
        rf"(?:我)?(?:在)?(.+?)(?:上)?(?:一共|总共)?(?:{_SPEND}|支出|消费|花费)", compact
    )
    english = re.fullmatch(r"how much did i spend on (.+)|(.+) (?:spending|expenses)", text)
    label = match[1] if match else (english[1] or english[2]) if english else None
    if label in _ALIASES:
        return "category", _ALIASES[label]
    merchant = re.fullmatch(
        rf"(?:我)?(?:在|商户\s*)(.+?)\s*(?:一共|总共)?{_SPEND}|(.+?)一共{_SPEND}|"
        r"how much did i spend at (.+)|(?:total )?spending at (.+)",
        text,
    )
    if merchant:
        name = next(item for item in merchant.groups() if item).strip(' “”"')
        unknown_period = re.search(
            r"(?:去年|今年|昨天|今天|上周|本周|过去\d+天|\b(?:yesterday|today|last week)\b)", name
        )
        if name and len(name) <= 100 and not unknown_period:
            return "merchant", name
    raise ValueError(_EXAMPLES)


class OfflinePlanner:
    """Match whole supported questions, rejecting stray dates and unknown intents."""

    def __init__(self, today: date | None = None) -> None:
        self.today = today

    def plan(self, question: str) -> QueryPlan:
        """Compile fixed SQL, keeping every merchant, month and limit out of SQL text."""
        if not 0 < len(question) <= 512:
            raise ValueError(_EXAMPLES)
        text = clean(question).casefold().strip(" ?!。")
        text = re.sub(r"^(?:请问|帮我查一下|show (?:me )?(?:my )?)\s*", "", text)
        text, month = _period(text, self.today or date.today())
        text = re.sub(r"^what are (?:my |the )?(?=top )", "", text)
        text = re.sub(r"^how much have i spent\b", "how much did i spend", text)
        intent: Intent = "total"
        params: dict[str, str | int] = {}
        filters = ["kind = 'expense'"]
        subject = ""
        if month:
            filters.append(RANGE)
            params.update(month_bounds(month))
        top = _TOP.fullmatch(text)
        if top:
            intent = "top"
            limit = int(next(n for n in top.groups() if n))
            if not 1 <= limit <= 100:
                raise ValueError("Top N must be between 1 and 100.")
            params["limit"] = limit
        else:
            for candidate, pattern in _QUESTIONS.items():
                if re.fullmatch(pattern, text):
                    intent = candidate
                    break
        if intent in {"recurring", "duplicates"}:
            # These plans require ordered history and the exact same rules as audit.
            return QueryPlan(intent, EVENT_SQL, {}, None, month)
        if intent == "total":
            field, subject = _subject(text)
            if field == "category":
                filters.append("category = :category")
                params["category"] = subject
            elif field == "merchant":
                filters.append("instr(merchant_key, :merchant) > 0")
                params["merchant"] = merchant_key(subject)
        else:
            filters.append("net_cents > 0")
        where = " FROM ledger WHERE " + " AND ".join(filters)
        selection = "SELECT id" + where
        if intent == "top":
            order = " ORDER BY net_cents DESC, occurred_at, id LIMIT :limit"
            sql = "SELECT id, occurred_at, merchant, category, net_cents" + where + order
            selection += order
        elif intent == "categories":
            sql = (
                "SELECT category, SUM(net_cents) AS net_cents" + where
                + " GROUP BY category ORDER BY net_cents DESC, category"
            )
        elif intent == "trend":
            sql = (
                "SELECT substr(occurred_at, 1, 7) AS month, SUM(net_cents) AS net_cents"
                + where + " GROUP BY month ORDER BY month"
            )
        else:
            sql = "SELECT COALESCE(SUM(net_cents), 0) AS net_cents" + where
        return QueryPlan(intent, sql, params, witness_sql(selection), month, subject)
