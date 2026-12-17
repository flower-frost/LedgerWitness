"""Deterministic fixtures using real files and isolated ledgers."""

from __future__ import annotations

from collections.abc import Callable
from itertools import count
from pathlib import Path

import pytest

from ledgerwitness.storage.database import initialize
from ledgerwitness.storage.imports import import_file

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "本地 #100% 账本.db"
    initialize(path)
    return path


@pytest.fixture
def sample(db: Path) -> Path:
    for name in ("wechat.csv", "alipay.csv", "bank.csv"):
        import_file(db, EXAMPLES / name)
    return db


@pytest.fixture
def statement(tmp_path: Path) -> Callable[[str], Path]:
    index = count()

    def write(contents: str) -> Path:
        path = tmp_path / f"账单{next(index)}.csv"
        path.write_text(contents, encoding="utf-8", newline="")
        return path

    return write
