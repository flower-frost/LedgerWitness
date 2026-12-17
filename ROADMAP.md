# Roadmap

## Phase 0 · Local foundation

- Package, console entry point and offline development workflow.
- Architecture notes, synthetic fixtures and a local Git history.

## Phase 1 · A verifiable offline CLI

- Import WeChat Pay, Alipay and generic CSV statements atomically.
- Keep exact cents, reconcile credits and separate neutral transfers.
- Explain renewals, increases, duplicate charges and spending outliers.
- Execute user SQL and offline question plans in a shared read-only sandbox.
- Verify behavior through unit tests, CLI exit codes and reproducible examples.

## Phase 2 · Proposed evaluation work

Start with a small bilingual benchmark. Label each question with its intended scope, totals, evidence IDs and cases where clarification is required. Measure both answer accuracy and evidence accuracy. Keep the offline planner as a baseline.

Consider an opt-in planner adapter for Ollama, OpenAI or DeepSeek only after a privacy review. A proposed plan still needs independent SQL validation, result checking and explicit user control over what data can leave the machine. No credentials or provider SDKs are needed for Phase 1.

Other candidates include user-confirmed refund matches, bank and wallet overlap review, editable category mappings and migration tests for new export layouts. A web interface, server database, containers and hosted automation are outside the current scope.
