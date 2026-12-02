# CloudNova Invoice Pipeline

CloudNova is an end-to-end invoice data pipeline and read-only natural-language query application. It reads a raw invoice CSV, normalizes and validates every row, quarantines rejected data, builds a DuckDB invoice star schema, and answers stakeholder questions through either allowlisted metrics or constrained LiteLLM-generated SQL.

The architecture is documented in [docs/architecture.md](docs/architecture.md). The governing contract is [specs/data_contract.md](specs/data_contract.md).

## Run in 3 minutes

```bash
uv sync
cp .env.example .env
uv run python -m app
```

Set `OPENROUTER_API_KEY` in `.env` to enable general LLM-generated SQL. Static stakeholder metrics work without an API key.

Single-shot usage:

```bash
uv run python -m app --question "What was our total recognized revenue in USD for paid invoices in 2024?"
```

Skip the startup ingestion only for an already-built database:

```bash
uv run python -m app --skip-pipeline --question "How much have we given back in refunds?"
```

Run tests and evaluations:

```bash
uv run pytest -q tests/test_pipeline.py
uv run python -m evals.run_evals
```

## Contract assumptions

The implementation follows [specs/data_contract.md](specs/data_contract.md), with these explicit assumptions:

- Default FX rates are `USD=1.0`, `EUR=1.10`, and `GBP=1.25`; configure overrides through `FX_USD`, `FX_EUR`, and `FX_GBP`.
- Money and percentages use `Decimal`, never binary floats. USD conversion rounds only at the final `amount_usd` calculation.
- Annual MRR is exactly `amount_usd / 12`, rounded to two decimal places. Monthly MRR equals `amount_usd`.
- The primary grain is one row per `invoice_id`.
- Exact normalized duplicates use `exact_duplicate`.
- A conflicting valid group for the same `invoice_id` quarantines every row with `grain_conflict`; it does not choose one row or silently merge differences.
- Date parsing precedence is ISO `YYYY-MM-DD`, `MM/DD/YYYY`, `YYYY/MM/DD`, month-name `Mon D YYYY`, then `DD-MM-YYYY` / `DD/MM/YYYY`.

## Architecture trade-offs

- The pipeline favors a small embedded DuckDB database and transactional full reruns over incremental streaming. It is deterministic, inspectable, and easy to rerun.
- Static metric SQL is preferred for stakeholder questions because it is auditable and avoids model variability.
- LiteLLM is isolated behind an adapter, while SQL execution is guarded by curated-table allowlisting and read-only validation.
- The account dimension is deduplicated at `account_id`, preventing account-level churn from being counted per invoice.

## One more day

With one additional day, we would add:

1. SCD Type 2 account history with effective and end dates.
2. A dated FX lookup table instead of fixed environment rates.
3. A quarantine replay CLI for corrected or previously rejected source rows.
4. A GitHub Action running tests, reconciliation, evals, and SQL safety checks on every change.

## Honest limitations

- `DD-MM-YYYY` and `MM-DD-YYYY` are ambiguous on some slash/hyphen date forms. The implementation has an explicit precedence and will not infer a more likely convention without additional context.
- Near-duplicate rows that differ canonically are not auto-merged. Conflicting valid invoices are quarantined so the reconciliation invariant stays exact.
- NL-to-SQL may misinterpret undefined business terms or time ranges. Unsupported questions should be treated as assumptions or clarification requests rather than fabricated answers.
- Raw PII is not available to the NL-query layer. Queries against raw or quarantine tables are rejected.
