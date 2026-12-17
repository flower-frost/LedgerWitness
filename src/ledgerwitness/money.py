"""Exact helpers for decimal CNY input and integer-cent arithmetic."""

from __future__ import annotations

import re
import unicodedata

# A practical bound per transaction keeps absurd input out of SQLite INTEGER columns.
MAX_CENTS = 999_999_999_999_999
_AMOUNT = re.compile(
    r"(?P<before>[+-]?)\s*(?:¥|CNY|RMB)?\s*(?P<after>[+-]?)"
    r"(?P<whole>[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)"
    r"(?:\.(?P<fraction>[0-9]{1,2}))?\s*元?",
    re.IGNORECASE,
)


def parse_cents(value: str) -> int:
    """Parse a signed decimal amount without rounding or binary floating point."""
    token = unicodedata.normalize("NFKC", value).strip()
    match = _AMOUNT.fullmatch(token)
    if not match or (match["before"] and match["after"]):
        raise ValueError("Invalid CNY amount. Expected at most two decimal places.")
    units = match["whole"].replace(",", "").lstrip("0") or "0"
    if len(units) > 13:
        raise ValueError("Amount too large.")
    cents = int(units) * 100 + int((match["fraction"] or "").ljust(2, "0"))
    if cents > MAX_CENTS:
        raise ValueError("Amount too large.")
    return -cents if "-" in (match["before"], match["after"]) else cents


def format_cents(cents: int) -> str:
    """Format a signed integer number of cents as CNY."""
    if type(cents) is not int:
        raise TypeError("Expected integer cents.")
    units, fraction = divmod(abs(cents), 100)
    return f"{'-' if cents < 0 else ''}¥{units}.{fraction:02d}"
