# CloudNova Repository Contract

## Governing specification

- Treat [Data_Contract_Edited.md](/workspaces/ai-architect-sprint/Data_Contract_Edited.md) as the governing data contract. Use [Data_Contract_Raw.md](/workspaces/ai-architect-sprint/Data_Contract_Raw.md) only as raw source context.
- Do not invent, rename, weaken, or silently reinterpret fields, enums, grains, financial rules, or output contracts.
- The implementation must use Pydantic v2, Pandas or Polars, DuckDB, and LiteLLM/vendor adapters without hidden vendor coupling.
- Keep transformations modular, typed, deterministic, transactional, and idempotent.

## Exact invoice contracts

- Source grain: one CSV row is an invoice candidate.
- Curated grain: exactly one row per `invoice_id`.
- Clean invoice fields and types must match `Data_Contract_Edited.md` section 4.
- Required identifiers are `invoice_id` matching `^INV-[0-9]+$` and `account_id` matching `^ACC-[0-9]+$`.
- Canonical plan values are exactly `STARTER`, `PROFESSIONAL`, and `ENTERPRISE`.
- Canonical billing-cycle values are exactly `MONTHLY` and `ANNUAL`.
- Canonical status values are exactly `PAID`, `PENDING`, `FAILED`, `VOID`, `REFUNDED`, `CHARGED_BACK`, and `CANCELLED`.
- Revenue classes are derived only as `REALIZED` for paid invoices, `UNREALIZED` for pending/failed invoices, and `LOST` for void/refunded/charged-back/cancelled invoices.
- Region values are exactly `APAC`, `EMEA`, `LATAM`, and `NA`.
- Currency values are exactly `USD`, `EUR`, and `GBP`.
- Seats must be a positive integer. `discount_pct` must be in the inclusive range 0-100. CSAT must be 1-5 or null. Support tickets must be non-negative.
- `signup_date` and `invoice_date` must parse to real ISO dates and `invoice_date >= signup_date`.
- Optional contact email, industry, payment method, and CSAT values may be null. Invalid non-empty email values are validation errors, not silent nulls.

## Financial rules

- Never use binary floats or floating-point arithmetic for money or percentages.
- Use `Decimal`/decimal fixed precision for `amount`, `discount_pct`, FX rates, `amount_usd`, and `mrr_usd`.
- Default FX rates are USD `1.0`, EUR `1.10`, and GBP `1.25`.
- FX values must be environment-configurable, with missing configured rates failing explicitly rather than silently falling back to a hardcoded or 1.0 rate.
- Net amount is `amount * (1 - discount_pct / 100) * fx_rate`, rounded to 2 decimal places only at the final USD conversion.
- Annual MRR is exactly `amount_usd / 12`, rounded to 2 decimal places.
- Monthly MRR is exactly `amount_usd`.
- Recognized-revenue analysis uses only `PAID`/`REALIZED` invoices. Refund totals use returned absolute value explicitly.
- Churn is account-level: count distinct accounts where `churned = true`, divided by distinct accounts in the compared plan population.

## Reconciliation and quarantine

- Every source row must be accounted for by one of exactly four outcomes.
- Enforce this invariant on every run:

```text
raw_rows = retained_clean_rows + exact_duplicate_rows + validation_error_rows + grain_conflict_rows
```

- Never silently drop, omit, or replace a non-retained row.
- Write every exact duplicate, validation failure, and invoice-grain conflict to quarantine.
- Quarantine must contain exactly these audit fields: `source_table`, `source_row_number`, `original_row`, `failure_reason`, `failure_detail`, `ingested_at`, and `run_id`.
- Preserve the original raw row and source row number; do not store only normalized values.
- Exact duplicate detection is over fully matched normalized source values.
- Conflicting valid rows sharing `invoice_id` quarantine every conflicting row.
- Pipeline reruns must be deterministic and idempotent.
- Fail the run transaction and raise a reconciliation error if modeled plus quarantined rows does not equal raw rows.

## Configuration and credentials

- Store model credentials, API keys, endpoint overrides, and FX/model settings in environment variables or `.env`.
- Required model credential: `OPENROUTER_API_KEY` for OpenRouter-backed LiteLLM usage.
- Never hardcode credentials or API keys in source, SQL, prompts, logs, notebooks, exports, or tests.
- Never log secret values.
- FX configuration must be supplied as environment-backed settings and must be documented in the runtime configuration, for example `EUR_TO_USD` and `GBP_TO_USD`.
- USD FX is fixed at `1.0`.

## Curated storage

- Use DuckDB for the local analytical model.
- Maintain the invoice-level fact grain and the region, status, plan, account, and Gregorian calendar dimensions.
- Create revenue views/facts for only the governed classifications:
  - `realized_revenue`: paid invoices
  - `unrealized_revenue`: pending and failed invoices
  - `lost_revenue`: void, cancelled, refunded, and charged-back invoices
- Never expose raw PII to the NL-query layer.

## NL query contract

- Generate and execute only one read-only `SELECT` statement against curated DuckDB star-schema tables/views.
- Reject all DDL, DML, transaction control, `PRAGMA`, `ATTACH`, `COPY`, comments, semicolon multi-statements, and raw-table access.
- Use parameter binding for values; never interpolate model-generated SQL values.
- Return exactly this JSON shape:

```json
{
  "answer": "string or structured data",
  "generated_sql": "SELECT ...",
  "result": [],
  "assumptions": [],
  "row_count": 0
}
```

- `generated_sql` must be the exact SQL executed.
- Unsupported or ambiguous questions must return documented assumptions or ask for clarification; never fabricate an answer.
