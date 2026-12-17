"""Small, inspectable merchant normalization and category rules."""

from __future__ import annotations

import re
import unicodedata

# First match wins. Specific services come before broad shopping keywords.
RULES: dict[str, tuple[str, ...]] = {
    "数字订阅": (
        "订阅", "续费", "会员", "月卡", "年卡", "网盘", "音乐", "云空间",
        "subscription", "spotify", "netflix", "icloud", "video vip",
    ),
    "餐饮美食": (
        "餐饮", "美食", "食堂", "餐厅", "外卖", "小吃", "咖啡", "奶茶", "面馆",
        "面包", "饭店", "早餐", "火锅", "麦当劳", "肯德基", "瑞幸", "星巴克",
        "饿了么", "food", "dining", "coffee", "restaurant", "cafe",
    ),
    "交通出行": (
        "交通", "出行", "公交", "地铁", "打车", "滴滴", "单车", "铁路", "火车",
        "12306", "加油", "停车", "机票", "taxi", "metro", "transport", "transit",
    ),
    "学习办公": (
        "学习", "办公", "书店", "图书", "文具", "教材", "打印", "课程",
        "教育", "学费", "培训", "books", "education", "office",
    ),
    "医疗健康": (
        "医疗", "健康", "医院", "药房", "药店", "诊所", "体检", "medical", "health",
    ),
    "娱乐休闲": (
        "娱乐", "休闲", "电影", "影院", "游戏", "演出", "旅游", "健身", "门票",
        "cinema", "movie", "entertainment",
    ),
    "转账充值": ("转账", "转帐", "提现", "充值", "还款", "划转", "transfer", "recharge"),
    "日用购物": (
        "购物", "日用", "超市", "便利店", "商店", "百货", "商场", "淘宝", "天猫",
        "京东", "拼多多", "服饰", "数码", "shopping", "grocery", "groceries", "market",
    ),
}
CATEGORIES = (*RULES, "其他")


def clean(value: str) -> str:
    """Normalize spreadsheet padding, full-width text and embedded whitespace."""
    return " ".join(unicodedata.normalize("NFKC", value).strip("\ufeff").split())


def merchant_key(name: str) -> str:
    """Fold superficial variations without guessing that distinct branches are equal."""
    name = re.sub(r"^(?:微信支付|支付宝|财付通)[*·\-: ]+", "", clean(name).casefold())
    return re.sub(r"[\s·._\-*]+", "", name) or clean(name).casefold()


def classify(merchant: str, description: str, hint: str = "") -> str:
    """Honor explicit standard categories, then try recognizable keywords."""
    if hint in CATEGORIES:
        return hint
    for text in (hint.casefold(), f"{merchant} {description}".casefold()):
        for category, keywords in RULES.items():
            if any(keyword in text for keyword in keywords):
                return category
    return "其他"
