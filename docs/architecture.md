# LedgerWitness architecture

A statement enters through a CSV adapter. From then on, reports work with integer cents and stable local IDs. Follow the path of the ¥99.90 credit in `examples/bank.csv` to see why a refund affects so many components.

## Component boundaries

```mermaid
flowchart LR
    CLI["Typer CLI"] --> Reader["CSV reader and normalization"]
    Reader --> Writer["Atomic importer"]
    Writer --> Link["Refund reconciliation"]
    Link --> DB[("Local SQLite")]
    CLI --> Audit["Audit engine"]
    Audit -->|"constant SELECT and run log"| DB
    CLI --> Planner["QueryPlanner"]
    Planner -->|"QueryPlan"| Ask["Answer service"]
    CLI --> Reports["Summary and SQL"]
    Ask --> Sandbox["Read-only sandbox"]
    Reports --> Sandbox
    Sandbox -->|"snapshot"| DB
    Audit --> Rules["Pure detectors"]
    Ask --> Rules
    Ask --> View["Rich or JSON"]
    Reports --> View
    Audit --> View
    Writer --> View
```

| Boundary | File under `src/ledgerwitness/` | Contract |
| --- | --- | --- |
| Entry points | `cli.py` | Arguments, output format and exit policy. No SQL concatenation from user text. |
| Parsing | `importers/csv_reader.py`, `importers/normalize.py` | `parse_statement` returns a complete validated `Statement` or raises before writing. |
| Domain | `models/__init__.py`, `money.py` | Immutable typed events. `parse_cents` and `format_cents` convert only at the boundary. |
| Persistence | `storage/database.py`, `storage/schema.py` | URI modes, transaction lifetime, schema version and foreign keys. |
| Identity | `storage/imports.py` | `fingerprint` and `import_file` handle repeated files, overlapping exports and conflicts. |
| Netting | `storage/netting.py`, `storage/reports.py` | `reconcile` builds refund links. The `ledger` view supplies the amounts used by `summary` and questions. |
| Rules | `audit/engine.py`, `audit/recurring.py`, `audit/rules.py` | `detect` applies pure rules. `run_audit` persists a snapshot of the findings. |
| SQL | `query/validate.py`, `storage/sandbox.py` | `validate_sql`, `authorize` and `execute_readonly` enforce the same restrictions for users and planners. |
| Questions | `query/planner.py`, `query/offline.py`, `query/answer.py` | The planner returns a plan. `ask` executes it and formats the actual results. |
| Display | `reporter/render.py` | Rich for people, stable JSON for scripts. |

## One purchase, two events

```mermaid
flowchart TD
    Expense["B002 · purchase 23990 cents"] --> Parse["Validate and normalize"]
    Refund["B003 · refund 9990 cents, refund_of B002"] --> Parse
    Parse --> Identity["File SHA-256 and event fingerprints"]
    Identity --> Insert["BEGIN IMMEDIATE, insert or skip"]
    Insert --> Pair["Resolve refund within the same source"]
    Pair --> Commit["Commit batch and links together"]
    Commit --> Ledger["ledger · purchase net 14000, credit net 0"]
    Ledger --> Aggregate["SUM net_cents"]
    Ledger --> Witness["Purchase and credit IDs"]
    Aggregate --> Answer["Answer with supporting rows"]
    Witness --> Answer
```

The import is all-or-nothing. The CSV is decoded and parsed before opening a write transaction. `database` uses explicit `BEGIN IMMEDIATE` and `COMMIT`. Closing a connection with an unfinished transaction rolls it back. Reader connections hold a single snapshot for both the answer and its evidence. The file uses SQLite's default journal mode.

### Tables and integrity

- `import_batches` has one row per source and file digest. It stores counts and creation time, without a copy of the CSV or its path.
- `transactions` stores one event per local integer ID. Its composite foreign key binds the source to the batch. The schema uses `STRICT` tables, nonnegative integer checks, an event fingerprint and uniqueness on source, external ID and kind. Indexes cover dates, categories, merchant and amount, and batch lookup.
- `refund_matches` maps each refund to at most one purchase. Multiple partial refunds may refer to one purchase. Reconciliation runs inside the import transaction and considers old and new events, so the credit may arrive first.
- `audit_runs` records the month, duplicate window, rules version, snapshot size, findings and run time. Audit timestamps never affect the returned findings. `ask` does not create an audit run.
- `ledger` is a view. Only purchases contribute to net spending, only income rows contribute to income. A neutral transfer has zero effect on both totals.

`PRAGMA application_id` and `user_version` distinguish this schema from unrelated files. `init` refuses to initialize an unrelated nonempty database. Schema discovery precedes installation of the read-only authorizer.

### Money and identity

Monetary input is parsed as digits, with an optional sign, currency symbol, grouping commas and up to two fractional digits. The fraction is padded to two digits, never rounded. Amounts enter SQLite as positive integer cents with direction carried by `kind`. Built-in totals use integer `SUM`. SQLite integer overflow fails the query. Handwritten SQL can still request other types.

A fingerprint hashes a canonical JSON tuple of source, platform ID, timestamp, normalized merchant, kind, amount and refund reference. Without a platform ID, description and occurrence number distinguish repeated otherwise identical rows in one export. A matching ID with incompatible immutable fields aborts the batch. A later cumulative refund flag may increase the known refund. The ID is local to the source and kind. Matching a bank transaction to a wallet transaction remains outside Phase 1.

### Reconciliation

1. Try `refund_of` or a matching platform ID. Require an earlier or simultaneous purchase in the same source and enough unallocated amount.
2. With no explicit reference, consider an exact amount at the same normalized merchant within the previous 90 days. Prefer a unique purchase already marked fully refunded. Leave ambiguous credits unmatched.
3. For each purchase, take the greater of the declared cumulative refund and the sum of linked credits. Subtract it once. For B002 this is `23990 - 9990 = 14000`.
4. Credit the original purchase month. A late refund can change a previously viewed month. An unresolved credit contributes to `unmatched_refund_cents` and generates an informational finding.

## Audit evidence

Detectors consume `EVENT_SQL` in increasing `occurred_at, id` order. A month filter includes earlier context for subscription and anomaly detection. The month of the triggering charge selects a risk finding. Exclusions follow the purchase month. Each `AuditFinding` carries the rule, severity, amount, reason, supporting IDs and numeric or calendar details.

| Rule | Evidence and decision |
| --- | --- |
| `recurring` | Group by normalized merchant. At most one observation per day. Require at least three consecutive charges and equal starting prices. A week tolerates one day. Calendar months, quarters and years tolerate 3, 5 and 7 days after clamping to the last valid day of the target month. |
| `price_hike` | For a qualifying run, report the increase in cents and both the previous and new price. |
| `duplicate` | Compare adjacent equal gross charges at the same normalized merchant. The default inclusive window is 600 seconds. Refunded charges are excluded from this and the recurring rule. Keep both charges in the ledger. |
| `outlier` | Compare against at most 31 earlier positive net charges in the same category. Require at least five. Flag an amount at least three times the lower median and more than six median absolute deviations above it. The ratio protects against zero MAD. Lower medians keep thresholds in integer cents. |
| `transfer`, `refund`, `unmatched_refund` | Explain exclusions, credited amounts and unresolved rows. These informational findings alone do not fail an audit. |

The algorithms favor reviewable decisions. Interleaved purchases at a subscription merchant can break a sequence. A cafeteria visited every week might resemble a subscription. A single alert never modifies a payment.

## SQL and question boundaries

1. `OfflinePlanner.plan` matches a complete supported question. Dates, merchant substrings and limits become bound values. An unsupported question fails before execution. The `QueryPlanner` protocol exposes no SQLite connection.
2. `read_session` opens a quoted file URI in `mode=ro`, sets `query_only` and disables trusted schema features. The authorizer permits only `SQLITE_SELECT`, selected `SQLITE_READ` objects and approved `SQLITE_FUNCTION` calls. Transactions, PRAGMAs, attachment, schema changes, writes and extension loading are denied.
3. `validate_sql` checks the outer statement and rejects extra statements. SQLite performs parsing and authorization independently. Limits on expression depth, value length, execution steps and returned data prevent silent partial results. This is a bounded local read interface, not a general isolated code execution environment.
4. Aggregate questions execute both a result SQL statement and an evidence SQL statement inside one read transaction. The latter includes linked refunds, even across months. Before showing a result, `verify_evidence` recomputes totals or groups from the witness rows, rejecting inconsistent results. This checks arithmetic, not whether the planner chose the right intent. Recurring and duplicate questions execute `EVENT_SQL` and reuse `detect`. The response shows the SQL, parameters and exact supporting rows.
5. JSON returns integer cents. Raw SQL returns columns and positional rows so duplicate aliases do not overwrite values. A BLOB is represented as an object with a hex string.

Treat database files, raw SQL output and JSON as sensitive. The authorizer controls operations, not who may read the file. Future model-proposed SQL must pass the same checks. Query intent and whether a proposed statement actually answers a question also require evaluation before any model integration.
