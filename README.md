# LedgerWitness

[简体中文](README.zh-CN.md) · [Architecture](docs/architecture.md) · [Research](docs/research.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)

**Your ¥15 membership quietly jumped to ¥22. A café charged you twice in four minutes. A bank transfer made your monthly spend look ¥1,900 higher than it actually was.**

Personal bills from WeChat Pay, Alipay, and bank cards come in incompatible CSV formats, mixed encodings, and messy refund conventions. Most people either give up on reconciling them, upload private bank statements to a cloud app, or paste raw numbers into an LLM and hope its arithmetic isn't hallucinated.

**LedgerWitness** is a local-first, completely offline CLI for personal bill auditing and verifiable SQL Q&A:

- **One clean local ledger**: imports WeChat Pay, Alipay, and generic bank CSVs atomically into a local SQLite file, storing every amount as exact integer cents.
- **Honest net spending**: matches refunds back to the original purchase (without double-counting) and separates neutral self-transfers (withdrawals, top-ups, credit card repayments).
- **Deterministic audit alerts**: catches sneaky recurring subscriptions, price hikes, short-window duplicate charges, and category spending outliers — every finding cites exact transaction IDs so you can check the receipts yourself.
- **Verifiable answers, not black-box math**: every `ask` answer prints the exact read-only SQL, bound parameters, and individual `witness_rows`, and re-checks the arithmetic in Python before displaying a single number.

No account. No telemetry. No cloud upload. No API key.

---

## Quickstart (Windows PowerShell)

Requires Python 3.13+. From the repository root:

```powershell
# 1. Create a virtual environment, activate it, and install in editable mode
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# 2. Point to an isolated demo database so sample bills stay separate from your real ledger
$env:LEDGERWITNESS_DB = ".\demo.db"

# 3. Initialize, import the 3 sample statements, and verify idempotent re-import
ledgerwitness init
ledgerwitness import examples\wechat.csv
ledgerwitness import examples\alipay.csv
ledgerwitness import examples\bank.csv
ledgerwitness import examples\wechat.csv

# 4. Inspect March 2026 summary, run the audit, ask a question, and test read-only SQL
ledgerwitness summary --month 2026-03
ledgerwitness audit --month 2026-03
ledgerwitness ask "How much did I spend on food in 2026-03?"
ledgerwitness sql "SELECT id, occurred_at, merchant, net_cents FROM ledger WHERE id IN (8, 9)"
```

> **Without activating `.venv`**, replace `ledgerwitness` with `.\.venv\Scripts\ledgerwitness.exe`.
>
> **Offline reinstall** (if `.venv` already has dependencies installed):
> ```powershell
> .\.venv\Scripts\pip.exe install --no-build-isolation --no-deps -e .
> ```

---

## Real Verified Output (Sample Bills)

The three synthetic CSVs under `examples/` contain 30 rows total across January–March 2026: importing them yields **29 stored transactions** (15 WeChat, 8 Alipay with 1 cancelled order ignored, 6 bank). Re-importing `examples\wechat.csv` imports **0** new rows and skips all **15** duplicates.

### 1. Monthly summary (`ledgerwitness summary --month 2026-03`)

```text
Summary · 2026-03 · 27 records
Ledger

  Metric                           CNY
 ───────────────────────────────────────────
  Net spending · 净支出            ¥764.50
  Income · 总收入                  ¥4600.00
  Gross purchases · 消费原额       ¥924.30
  Refunds applied · 已冲销         ¥159.80
  Transfers excluded · 排除自转    ¥1900.00
  Unmatched credits · 待核对退款   ¥0.00

Categories

  category   Payments   Net
 ───────────────────────────────
  餐饮美食   8          ¥367.80
  日用购物   2          ¥208.20
  学习办公   3          ¥84.90
  娱乐休闲   1          ¥42.00
  医疗健康   1          ¥32.60
  数字订阅   1          ¥22.00
  交通出行   3          ¥7.00

Top Merchants

  merchant     Payments   Net
 ─────────────────────────────────
  松花江火锅   1          ¥268.00
  京东自营店   1          ¥140.00
  学府路超市   1          ¥68.20
  学苑食堂     5          ¥63.80
  校园书店     1          ¥46.30
```

Gross purchases (¥924.30) minus reconciled refunds (¥59.90 book return + ¥99.90 partial refund = ¥159.80) equals **¥764.50**. The ¥1,900.00 in withdrawals, top-ups, and credit card repayments stays out of both spending and income.

### 2. Spending audit (`ledgerwitness audit --month 2026-03`)

```text
Audit · 9 findings · 4 need review
HIGH  duplicate  北门咖啡  ¥18.00
  Two equal charges 240s apart. Check both receipts.
  witness_tx_ids  [8, 9]
MEDIUM  outlier  松花江火锅  ¥268.00
  餐饮美食: at least 3x median ¥13.20 and above median + 6 MAD (¥0.90 MAD).
  witness_tx_ids  [3, 4, 5, 6, 7, 8, 9, 10]
MEDIUM  price_hike  松果音乐  ¥7.00
  Monthly price rose from ¥15.00 to ¥22.00.
  witness_tx_ids  [1, 2, 15]
MEDIUM  recurring  松果音乐  ¥22.00
  3 consecutive monthly charges. Verify renewal settings.
  witness_tx_ids  [1, 2, 15]
INFO  refund  北门书店  ¥59.90
  Refund applied once to the original purchase.
  witness_tx_ids  [13, 14]
INFO  refund  京东自营店  ¥99.90
  Refund applied once to the original purchase.
  witness_tx_ids  [25, 26]
INFO  transfer  本人的储蓄卡  ¥500.00
  Neutral or internal transfer excluded from spending and income.
  witness_tx_ids  [11]
INFO  transfer  本人余额  ¥200.00
  Neutral or internal transfer excluded from spending and income.
  witness_tx_ids  [20]
INFO  transfer  本人信用卡  ¥1200.00
  Neutral or internal transfer excluded from spending and income.
  witness_tx_ids  [27]
```

- **Duplicate charge (`[8, 9]`)**: two ¥18.00 charges at `北门咖啡`, 240 seconds apart. Both remain in your spending total until an actual refund arrives — LedgerWitness never silently deletes a charge.
- **Month-end renewal & price hike (`[1, 2, 15]`)**: `松果音乐` billed ¥15.00 on Jan 31, ¥15.00 on Feb 28 (handling short months and whitespace differences in `松果 音乐`), and ¥22.00 on Mar 31.
- Adding `--fail-on-findings` exits with code **`1`** whenever at least one `HIGH` or `MEDIUM` finding is present (useful in local scripts).

### 3. Verifiable Q&A with SQL + witness rows (`ledgerwitness ask "2026年3月吃饭花了多少钱？"`)

```text
Answer · 结论
2026-03
餐饮美食 净支出 ¥367.80
SQL
SELECT COALESCE(SUM(net_cents), 0) AS net_cents FROM ledger WHERE kind = 'expense' AND occurred_at >= :start AND occurred_at < :end AND category = :category
{"start": "2026-03-01", "end": "2026-04-01", "category": "餐饮美食"}
Witness SQL
WITH chosen AS (SELECT id FROM ledger WHERE kind = 'expense' AND occurred_at >= :start AND occurred_at < :end AND category = :category)
SELECT id, occurred_at, merchant, category, kind, amount_cents, refunded_cents, net_cents, matched_expense_id
FROM ledger
WHERE id IN (SELECT id FROM chosen)
   OR matched_expense_id IN (SELECT id FROM chosen)
ORDER BY occurred_at, id
{"start": "2026-03-01", "end": "2026-04-01", "category": "餐饮美食"}
Witness rows · 逐笔证据 (8)

  ID   Time                  Merchant     Kind      Amount    Net
 ─────────────────────────────────────────────────────────────────────
  3    2026-03-02 08:15:00   学苑食堂     expense   ¥12.30    ¥12.30
  4    2026-03-03 12:21:00   学苑食堂     expense   ¥13.20    ¥13.20
  5    2026-03-05 18:00:00   学苑食堂     expense   ¥11.80    ¥11.80
  6    2026-03-06 11:50:00   学苑食堂     expense   ¥12.50    ¥12.50
  7    2026-03-09 12:30:00   学苑食堂     expense   ¥14.00    ¥14.00
  8    2026-03-11 15:10:00   北门咖啡     expense   ¥18.00    ¥18.00
  9    2026-03-11 15:14:00   北门咖啡     expense   ¥18.00    ¥18.00
  10   2026-03-15 18:30:00   松花江火锅   expense   ¥268.00   ¥268.00
```

Both the aggregate SQL and the witness SQL run inside one read-only SQLite snapshot, and `verify_evidence` re-sums `witness_rows` before printing the answer.

### 4. Read-only SQL sandbox (`ledgerwitness sql "DROP TABLE transactions"`)

```text
Error: Read-only SQL must start with SELECT or WITH.
```

Exit code: **`2`**. Even if a statement somehow bypassed the syntax precheck, SQLite itself is opened with URI `mode=ro`, `PRAGMA query_only = ON`, a strict default-deny `set_authorizer` whitelist, and `set_progress_handler` step limits.

---

## More Questions & Queries to Try

```powershell
ledgerwitness ask "monthly spending trend" --format json
ledgerwitness ask "top 5 expenses"
ledgerwitness ask "how much did I spend at 北门咖啡?"
ledgerwitness ask "subscriptions"
ledgerwitness ask "duplicate charges"
ledgerwitness sql "SELECT category, SUM(net_cents) AS cents FROM ledger GROUP BY category ORDER BY cents DESC"
```

- Relative terms like `"this month"` use your machine's local calendar date. Because the sample bills are from Jan–Mar 2026, pass an explicit month like `2026-03` when exploring the demo.
- Unsupported questions fail fast with example prompts and exit code `2` instead of guessing.
- Subscription and duplicate questions run the exact same deterministic Python detectors as `audit` over the SQL result.

---

## Command Reference & Exit Codes

Database path resolution order: `--db PATH` > `LEDGERWITNESS_DB` env var > `.\ledgerwitness.db`.
Every command supports `--format text|json`. In JSON output, monetary fields ending in `_cents` are always exact integers.

| Command | What it does |
| --- | --- |
| `init` | Create a new SQLite ledger or verify an existing one's schema. |
| `import FILE [--source auto\|wechat\|alipay\|generic]` | Validate the entire CSV before writing; commit atomically and report counts. |
| `summary [--month YYYY-MM]` | Show net spending, income, refunds, exclusions, categories, top 5 merchants, SQL, and witness IDs. |
| `audit [--month YYYY-MM] [--window-minutes 10] [--fail-on-findings]` | Persist an audit run, list actionable findings and exclusions, and print the query SQL. |
| `sql "SELECT ..."` | Run a single read-only `SELECT` or non-recursive `WITH ... SELECT`. JSON uses positional rows so repeated column names are preserved. |
| `ask "QUESTION"` | Answer a supported English or Chinese question locally with SQL, parameters, and witness rows. |

### Exit codes

| Exit code | Meaning |
| :---: | --- |
| `0` | Command succeeded (including `audit` without `--fail-on-findings`, or when only `INFO` findings exist). |
| `1` | `audit --fail-on-findings` found at least one `HIGH` or `MEDIUM` finding. |
| `2` | Invalid CLI input, bad CSV/database, unsupported `ask` question, malformed SQL, or blocked non-read-only SQL. Error details go to `stderr`. |

---

## Bringing Your Own Statements

```powershell
$env:LEDGERWITNESS_DB = ".\private\my-bills.db"
ledgerwitness init
ledgerwitness import ".\private\wechat-2026-03.csv" --source auto
ledgerwitness summary --month 2026-03
ledgerwitness audit --month 2026-03 --window-minutes 5
```

- **WeChat Pay & Alipay**: export detailed CSV bills with their introductory header notes intact. UTF-8, UTF-8 with BOM, and GBK are supported automatically. If your export is an `.xlsx` workbook, save it as CSV first.
- **Generic bank CSVs**: follow [examples/bank.csv](examples/bank.csv). Minimal example:
  ```csv
  date,merchant,description,amount,direction,transaction_id,refund_of,status
  2026-02-02,Campus cafe,Lunch,24.80,expense,C01,,posted
  2026-02-03,Campus cafe,Returned drink,6.00,refund,R01,C01,posted
  ```
- **Amounts & signs**: decimal CNY yuan with at most two decimal places. Separate debit/credit columns are supported; for a single signed amount without a `direction` column, negative means expense and positive means income.
- **Refunds**: link via `refund_of` or matching platform order ID when available; otherwise, only conservative same-source, same-merchant, exact-amount matches within 90 days are paired. Unmatched credits stay separated under `Unmatched credits` rather than being guessed away. Matched refunds credit the original purchase month.
- **Idempotency**: re-importing the exact same file is safe. Rows without platform IDs are fingerprinted by normalized content plus occurrence index within the file.

---

## Privacy, Scope, and Current Limitations

LedgerWitness is deliberately small and honest about what it does and does not do today:

- **Unencrypted SQLite file**: your `.db` file is a plain local SQLite database. Anyone who can read the file, your raw CSVs, or exported JSON can read your transactions. Keep personal data outside Git and use only trusted local DB files.
- **Read-only sandbox != access control**: the SQL sandbox prevents writes, schema changes, `PRAGMA`, `ATTACH`, and runaway queries, but intentionally allows reading all columns of your own ledger. It does not redact sensitive fields.
- **No cross-source deduplication yet**: if one purchase appears in both your WeChat Pay statement and the funding bank card statement, importing both will count it twice. Avoid importing overlapping funding sources for the same period.
- **Rule-based heuristics**: categories come from merchant keywords. Recurring detection requires at least 3 consecutive charges with matching starting prices; outlier detection requires at least 5 prior positive purchases in the same category. Alerts are prompts to verify receipts — never automatic edits.
- **Offline-only scope**: there is no hosted service, web UI, sync server, or live LLM call today. Any future opt-in LLM planner (see [ROADMAP.md](ROADMAP.md)) will stay behind the same read-only sandbox and evidence-verification gate.

---

## Docs & Development

Run the full test suite and linter locally:

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\ruff.exe check src tests
```

- [Architecture & Data Flow](docs/architecture.md) — module boundaries, SQLite schema, refund netting, audit rules, and SQL sandbox design
- [Ecosystem & Technical Research](docs/research.md) — verified comparison with Beancount, Firefly III, Actual Budget, Paisa, ezBookkeeping, Chinese bill importers, and SQLite sandboxing
- [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)
