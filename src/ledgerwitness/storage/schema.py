"""Version 1 ledger. Execute each statement in the caller's write transaction."""

from __future__ import annotations

from ledgerwitness.money import MAX_CENTS

APPLICATION_ID = 0x4C57544E
SCHEMA_VERSION = 1

SCHEMA = (
    """
    CREATE TABLE import_batches (
        id INTEGER PRIMARY KEY,
        source TEXT NOT NULL CHECK (source IN ('wechat','alipay','generic')),
        file_sha256 TEXT NOT NULL CHECK (length(file_sha256) = 64),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        total_rows INTEGER NOT NULL CHECK (total_rows >= 0),
        ignored_rows INTEGER NOT NULL CHECK (ignored_rows BETWEEN 0 AND total_rows),
        UNIQUE(source, file_sha256),
        UNIQUE(id, source)
    ) STRICT
    """,
    f"""
    CREATE TABLE transactions (
        id INTEGER PRIMARY KEY,
        batch_id INTEGER NOT NULL,
        source TEXT NOT NULL,
        fingerprint TEXT NOT NULL UNIQUE CHECK (length(fingerprint) = 64),
        external_id TEXT,
        occurred_at TEXT NOT NULL CHECK (length(occurred_at) = 19),
        merchant TEXT NOT NULL,
        merchant_key TEXT NOT NULL,
        description TEXT NOT NULL,
        category TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('expense','income','transfer','refund')),
        amount_cents INTEGER NOT NULL CHECK (amount_cents BETWEEN 1 AND {MAX_CENTS}),
        status TEXT NOT NULL,
        refund_of TEXT,
        declared_refund_cents INTEGER NOT NULL DEFAULT 0
            CHECK (declared_refund_cents BETWEEN 0 AND amount_cents),
        CHECK (kind = 'expense' OR declared_refund_cents = 0),
        CHECK (kind = 'refund' OR refund_of IS NULL),
        UNIQUE(source, external_id, kind),
        FOREIGN KEY (batch_id, source) REFERENCES import_batches(id, source)
    ) STRICT
    """,
    "CREATE INDEX tx_time ON transactions(occurred_at, id)",
    "CREATE INDEX tx_merchant ON transactions(merchant_key, amount_cents, occurred_at)",
    "CREATE INDEX tx_category ON transactions(category, occurred_at)",
    "CREATE INDEX tx_batch ON transactions(batch_id, source)",
    """
    CREATE TABLE refund_matches (
        refund_id INTEGER PRIMARY KEY REFERENCES transactions(id),
        expense_id INTEGER NOT NULL REFERENCES transactions(id),
        method TEXT NOT NULL CHECK (method IN ('reference','merchant_amount')),
        CHECK (refund_id <> expense_id)
    ) STRICT
    """,
    "CREATE INDEX refund_expense ON refund_matches(expense_id)",
    """
    CREATE TABLE audit_runs (
        id INTEGER PRIMARY KEY,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        month TEXT,
        window_minutes INTEGER NOT NULL CHECK (window_minutes > 0),
        rules_version INTEGER NOT NULL,
        transaction_count INTEGER NOT NULL,
        findings_json TEXT NOT NULL
    ) STRICT
    """,
    """
    CREATE VIEW ledger AS
    WITH credits AS (
        SELECT m.expense_id, SUM(r.amount_cents) AS linked_cents
        FROM refund_matches AS m JOIN transactions AS r ON r.id = m.refund_id
        GROUP BY m.expense_id
    ), events AS (
        SELECT t.*, m.expense_id AS matched_expense_id, m.method AS match_method,
               MAX(t.declared_refund_cents, COALESCE(c.linked_cents, 0)) AS refunded_cents
        FROM transactions AS t
        LEFT JOIN credits AS c ON c.expense_id = t.id
        LEFT JOIN refund_matches AS m ON m.refund_id = t.id
    )
    SELECT events.*,
           CASE WHEN kind = 'expense' THEN amount_cents - refunded_cents ELSE 0 END
               AS net_cents,
           CASE WHEN kind = 'income' THEN amount_cents ELSE 0 END AS income_cents,
           CASE WHEN kind = 'transfer' THEN amount_cents ELSE 0 END AS transfer_cents,
           CASE WHEN kind = 'refund' AND matched_expense_id IS NULL THEN amount_cents ELSE 0 END
               AS unmatched_refund_cents
    FROM events
    """,
    f"PRAGMA application_id = {APPLICATION_ID}",
    f"PRAGMA user_version = {SCHEMA_VERSION}",
)
