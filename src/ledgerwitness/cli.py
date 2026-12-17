"""LedgerWitness CLI. Exit 0 on success, 1 on requested findings, 2 on invalid input."""

from __future__ import annotations

import json
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated

import typer

from .audit.engine import run_audit
from .audit.evidence import EVENT_SQL
from .query.answer import ask
from .reporter import render as display
from .storage.database import initialize
from .storage.imports import import_file
from .storage.reports import summary
from .storage.sandbox import execute_readonly

app = typer.Typer(
    name="ledgerwitness",
    help="Audit local bills and check the SQL behind each answer.",
    add_completion=False,
    no_args_is_help=True,
    pretty_exceptions_show_locals=False,
)
DEFAULT_DB = Path("ledgerwitness.db")
Database = Annotated[Path, typer.Option("--db", envvar="LEDGERWITNESS_DB", help="SQLite file.")]
Output = Annotated[str, typer.Option("--format", help="text or json")]
Month = Annotated[str | None, typer.Option("--month", help="Calendar month YYYY-MM.")]


@app.callback()
def configure() -> None:
    """Use UTF-8 when a Windows shell pipes or redirects output."""
    if sys.platform == "win32":
        for stream in (sys.stdout, sys.stderr):
            if stream in (sys.__stdout__, sys.__stderr__) and hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")


@contextmanager
def _guard(output: str) -> Iterator[None]:
    try:
        if output not in {"text", "json"}:
            raise ValueError("Expected --format text or json.")
        yield
    except (OSError, ValueError, sqlite3.Error, OverflowError) as exc:
        message = str(exc)
        if output == "json":
            message = json.dumps({"error": message}, ensure_ascii=False)
        else:
            message = f"Error: {message}"
        typer.echo(message, err=True)
        raise typer.Exit(code=2) from exc


@app.command("init")
def init_command(db: Database = DEFAULT_DB, output: Output = "text") -> None:
    """Create or verify the local SQLite ledger."""
    with _guard(output):
        initialize(db)
        display.render({"db": str(db), "initialized": True}, output, display.initialized)


@app.command("import")
def import_command(
    file: Path,
    source: Annotated[str, typer.Option(help="auto, wechat, alipay or generic")] = "auto",
    db: Database = DEFAULT_DB,
    output: Output = "text",
) -> None:
    """Import a UTF-8 or GBK CSV as one atomic batch."""
    with _guard(output):
        result = import_file(db, file, source)
        display.render(asdict(result), output, display.imported)


@app.command("summary")
def summary_command(
    month: Month = None,
    db: Database = DEFAULT_DB,
    output: Output = "text",
) -> None:
    """Show net spending, exclusions, categories and the five largest merchants."""
    with _guard(output):
        display.render(summary(db, month), output, display.summarized)


@app.command("audit")
def audit_command(
    db: Database = DEFAULT_DB,
    month: Month = None,
    output: Output = "text",
    fail_on_findings: Annotated[bool, typer.Option("--fail-on-findings")] = False,
    window_minutes: Annotated[int, typer.Option("--window-minutes", help="Duplicate window.")] = 10,
) -> None:
    """Audit recurring charges, duplicates, unusual spending and exclusions."""
    with _guard(output):
        findings = run_audit(db, month, window_minutes)
        actionable = sum(f.severity in {"high", "medium"} for f in findings)
        display.render(
            {
                "month": month,
                "window_minutes": window_minutes,
                "finding_count": len(findings),
                "actionable_count": actionable,
                "findings": [asdict(f) for f in findings],
                "sql": EVENT_SQL,
            },
            output, display.audited,
        )
        if fail_on_findings and actionable:
            raise typer.Exit(code=1)


@app.command("sql")
def sql_command(statement: str, db: Database = DEFAULT_DB, output: Output = "text") -> None:
    """Execute one read-only SELECT or WITH ... SELECT."""
    with _guard(output):
        result = execute_readonly(db, statement)
        display.render(display.sql_payload(asdict(result)), output, display.selected)


@app.command("ask")
def ask_command(question: str, db: Database = DEFAULT_DB, output: Output = "text") -> None:
    """Answer an offline Chinese or English question with SQL and evidence."""
    with _guard(output):
        display.render(ask(db, question), output, display.answered)
