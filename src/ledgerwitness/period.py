"""Calendar helpers shared by the CLI, planner and detectors."""

from __future__ import annotations

import re
from datetime import date


def validate_month(month: str | None) -> str | None:
    """Require an unambiguous local calendar month."""
    if month is not None and (
        not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[012])", month) or month.startswith("0000")
    ):
        raise ValueError("Expected a month in YYYY-MM format.")
    return month


def month_bounds(month: str) -> dict[str, str]:
    """Bind an inclusive start and exclusive upper bound, including December."""
    validate_month(month)
    year, number = map(int, month.split("-"))
    if number < 12:
        following = f"{year:04d}-{number + 1:02d}-01"
    elif year < 9999:
        following = f"{year + 1:04d}-01-01"
    else:
        # No year 10000 in datetime. This sentinel sorts after the last possible event.
        following = "9999-12-31 23:59:59.999999"
    return {"start": date(year, number, 1).isoformat(), "end": following}
