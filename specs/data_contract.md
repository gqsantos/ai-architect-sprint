# CloudNova Invoice Data Pipeline and Natural-Language Query Technical Design

## 1. Purpose and scope

This design specifies a raw-to-curated invoice pipeline and a constrained natural-language-to-SQL query interface for the CloudNova invoice CSV.

Source: `data/raw/cloudnova_invoices.csv`

Observed source profile:
- 5,125 rows and 19 columns
- 5,000 distinct invoice IDs
- 82 exact duplicate-row excess records
- 292 missing contact emails
- 422 missing industries
- 637 missing payment methods
- 623 missing CSAT scores
- 142 syntactically invalid non-empty email values
- All signup and invoice dates are parseable by the formats defined in this specification

The design covers cleaning, Pydantic validation, quarantine, dimensional modeling, financial calculations, and grounded NL query generation. The source does not contain a `BUSINESS_CONTEXT.md`; where the source spec is silent, this document makes the assumptions explicit.

## 2. Architecture

```text
cloudnova_invoices.csv
        |
        v
Pandas/Polars ingestion
        |
        v
Text and type standardization
        |
        v
Pydantic CleanInvoice validation
        |
        v
Deduplicated invoice_clean + quarantine
        |
        v
DuckDB dimensional and fact tables
        |
        v
Read-only NL query tool / SQL API
```

Recommended implementation:
- Pandas for row-level cleanup and reproducibility
- Pydantic v2 for field contracts
- DuckDB for lightweight embedded analytical storage
- LiteLLM only behind the NL-query model adapter
- Static, allowlisted SQL templates for stakeholder metrics
- Optional Polars/Spark implementations behind the same service contract

No credentials or model keys belong in source control. FX rates and model settings belong in environment-backed configuration.

## 3. Processing pipeline

### 3.1 Raw

Ingest the CSV as text. Preserve the original row number and raw JSON representation for reconciliation and quarantine evidence. Do not infer types before the raw layer is recorded.

### 3.2 Clean

Apply the following transformations:

1. Trim leading and trailing whitespace and remove Unicode control characters.
2. Convert empty strings to `NULL`.
3. Convert invoice, account, region, plan, status, currency, and payment-method labels to uppercase canonical codes where specified.
4. Parse all supported date formats and output ISO `YYYY-MM-DD`.
5. Parse integer fields exactly; reject fractional, negative, or non-numeric values where the constraint applies.
6. Parse decimal money and percentage values from symbols, separators, and suffixes.
7. Parse booleans from `true`, `false`, `yes`, `no`, `y`, `n`, `1`, and `0`.
8. Mask or redact contact email in exports only if a privacy policy requires it. The recommended analytical pipeline retains email solely as a validated optional PII field and restricts direct access.

### 3.3 Deduplication

Compute an exact duplicate signature over normalized values for all 19 fields. Keep one row and send repeated rows to `quarantine` with reason `exact_duplicate`.

Then apply the business grain:
- Primary grain: one row per `invoice_id`
- If all valid rows for an invoice ID agree, keep one row
- If multiple valid rows disagree for the same invoice ID, quarantine every conflicting row with reason `grain_conflict`
- If a row fails parsing or Pydantic validation, quarantine it with reason `validation_error`

Reconciliation invariant:

```text
raw_rows = retained_clean_rows + exact_duplicate_rows
           + validation_error_rows + grain_conflict_rows
```

The pipeline is rerunnable: exact duplicate cleanup and target upserts are deterministic and idempotent.

### 3.4 Quarantine

Store `source_table`, `source_row_number`, `original_row`, `failure_reason`, `failure_detail`, `ingested_at`, and `run_id`.

Quarantine is part of the reconciliation count, not silently discarded data.

## 4. Clean invoice contract

| Field | Type | Required | Constraint |
|---|---|---:|---|
| invoice_id | string | yes | regex `^INV-[0-9]+$`; immutable source key |
| account_id | string | yes | regex `^ACC-[0-9]+$` |
| account_name | string | yes | 1-200 characters |
| contact_email | string or null | no | RFC-5322-style pattern; invalid non-empty values quarantine |
| region_code | enum | yes | APAC, EMEA, LATAM, NA |
| industry | enum or null | no | Education, Energy, Fintech, Gaming, Healthcare, Logistics, Manufacturing, Media, Retail, Travel |
| plan_code | enum | yes | STARTER, PROFESSIONAL, ENTERPRISE |
| billing_cycle_code | enum | yes | MONTHLY, ANNUAL |
| seats | integer | yes | > 0 |
| currency_code | enum | yes | USD, EUR, GBP |
| amount | decimal(16,2) | yes | finite; negative only for refund/credit status |
| discount_pct | decimal(5,2) | yes | 0-100 |
| status_code | enum | yes | controlled status mappings below |
| payment_method_code | enum or null | no | CREDIT_CARD, ACH, WIRE, INVOICE |
| signup_date | date | yes | valid date |
| invoice_date | date | yes | >= signup_date |
| churned | boolean | yes | |
| csat_score | integer or null | no | 1-5 |
| support_tickets | integer | yes | >= 0 |
| amount_usd | decimal(16,2) | derived | amount after discount and FX conversion |
| mrr_usd | decimal(16,2) | derived | normalized monthly contract value |

## 5. Canonical mappings

### Plan

| Raw normalized values | Canonical |
|---|---|
| STARTER, START, TIER 1, TIER1 | STARTER |
| PRO, PROFESSIONAL, TIER 2, TIER2 | PROFESSIONAL |
| ENTERPRISE, ENT, TIER 3, TIER3 | ENTERPRISE |

Unknown plan values quarantine as `validation_error`.

### Billing cycle

| Raw normalized values | Canonical |
|---|---|
| MONTHLY, MONTH | MONTHLY |
| ANNUAL, ANNUALLY, YEARLY, YEAR | ANNUAL |

### Status and revenue class

| Raw normalized values | Canonical status | Revenue class |
|---|---|---|
| PAID, COMPLETE, COMPLETED, SUCCESS | PAID | REALIZED |
| PENDING, AWAITING, IN_REVIEW | PENDING | UNREALIZED |
| FAILED, FAILURE, ERROR, DECLINED | FAILED | UNREALIZED |
| VOID, CANCELED, CANCELLED, REFUND, REFUNDED, CHARGED_BACK | LOST | LOST |

Unknown status values are quarantined.

### Booleans

Canonical `true` for `1`, `true`, `yes`, `y`; canonical `false` for `0`, `false`, `no`, `n`.

### Payment method

| Raw normalized values | Canonical |
|---|---|
| CREDIT CARD, CREDIT_CARD | CREDIT_CARD |
| ACH | ACH |
| WIRE TRANSFER, WIRE | WIRE |
| INVOICE | INVOICE |

## 6. Financial calculation contract

### 6.1 Missing FX

The source has an ISO currency code but no exchange-rate history. The pipeline must use a configured historical FX table keyed by `(currency_code, invoice_date)`; it must not silently replace a missing rate with 1.0. The initial demo configuration must define dated rates.

For deterministic local demonstrations, use:

| Currency | USD rate | Date scope |
|---|---:|---|
| USD | 1.000000 | all dates |
| EUR | 1.100000 | all dates |
| GBP | 1.250000 | all dates |

These are explicit demo assumptions, not production exchange-rate facts. Configuration should override them.

### 6.2 Net amount

```text
discounted_amount = amount * (1 - discount_pct / 100)
amount_usd = round(discounted_amount * fx_rate, 2)
```

Use `Decimal`, round only at the final conversion, and never floating-point arithmetic. Negative refunded or credit amounts remain negative.

### 6.3 MRR

```text
mrr_usd = amount_usd / 12 for ANNUAL
mrr_usd = amount_usd       for MONTHLY
```

Round to two decimals. MRR analysis should include only paid/realized invoices unless a stakeholder explicitly requests contracted MRR. Average MRR per account is:

```text
SUM(mrr_usd) / COUNT(DISTINCT account_id)
```

for each region and account population in scope.

### 6.4 Churn

Churned is an account-level boolean already supplied by the source. A plan comparison must calculate:

```text
churn_rate = COUNT(DISTINCT account_id) WHERE churned = true
             / COUNT(DISTINCT account_id) in plan
```

Use account-level planning. Do not count a row as churned once per invoice.

## 7. Curated model

### 7.1 Fact tables

**fact_invoice**: one row per invoice ID. Primary key `invoice_id`.

**realized_revenue**: subset of paid invoices. Grain one row per invoice. `amount_usd` contributes recognized revenue.

**unrealized_revenue**: subset of pending, in-review, failed, and declined invoices. `amount_usd` is the exposure.

**lost_revenue**: subset of void, canceled, refunded, and charged-back invoices. `amount_usd` is the loss/refund amount. Preserve `lost_reason` as REFUNDED, VOID, CANCELLED, or CHARGED_BACK; use absolute value only in explicit lost/refund totals.

If negative invoice amounts exist, realized revenue remains signed. Refund totals use absolute values to report money returned.

### 7.2 Dimensions

- `dim_region(region_key, region_code, region_name)`
- `dim_status(status_key, status_code, revenue_class)`
- `dim_plan(plan_key, plan_code, plan_name)`
- `dim_calendar(date_key, calendar_date, year, month, month_name, quarter)`
- `dim_account(account_key, account_id, account_name, signup_date, region_code, plan_code, churned)`

### 7.3 Star schema

`fact_invoice` joins to region, status, plan, account, and invoice calendar dimensions. Dates should not be duplicated as text in fact tables.

## 8. Natural-language query layer

The interface accepts a question and returns:

```json
{
  "answer": "string or structured data",
  "generated_sql": "SELECT ...",
  "result": [],
  "assumptions": [],
  "row_count": 0
}
```

### Required safety behavior

- Use LiteLLM through a vendor-isolated adapter.
- Generate only `SELECT` statements against curated tables.
- Reject data-definition, data-modification, PRAGMA, ATTACH, COPY, multi-statement, and comment syntax.
- Bind dates and numeric values; never interpolate model output.
- Expose a maximum row limit.
- Keep source tables and raw PII outside the model context.
- Return the executed SQL for auditability.
- On unsupported business concepts or ambiguous time periods, return a clarification or a documented assumption instead of guessing.

### Metric SQL definitions

**Paid recognized revenue in 2024:**
```sql
SELECT ROUND(SUM(amount_usd), 2)
FROM realized_revenue
WHERE invoice_calendar_date >= DATE '2024-01-01'
  AND invoice_calendar_date < DATE '2025-01-01';
```

**Average realized MRR per account by region:**
```sql
SELECT r.region_code,
       ROUND(SUM(f.mrr_usd) / NULLIF(COUNT(DISTINCT f.account_id), 0), 2) AS avg_mrr_per_account
FROM realized_revenue f
JOIN dim_region r ON r.region_code = f.region_code
GROUP BY r.region_code
ORDER BY avg_mrr_per_account DESC;
```

**Refund amount:**
```sql
SELECT ROUND(SUM(ABS(amount_usd)), 2)
FROM lost_revenue
WHERE lost_reason = 'REFUNDED';
```

## 9. Data quality rules

Hard failures quarantine the record:
- Missing required identifiers or names
- Invalid enum value
- Invalid date or reversed signup/invoice dates
- Invalid monetary or percentage value
- Seats or tickets outside constraints
- Invalid CSAT
- Invoice-to-account grain conflict

Soft warnings do not quarantine:
- Missing optional email
- Missing industry
- Missing payment method
- Missing CSAT

Soft validation rules:
- Flag negative amount unless status is lost/refund/credit
- Flag positive refund amount for sign review
- Flag duplicate account metadata where account attributes differ

## 10. Observability and operations

Log counts for raw, normalized, exact duplicates, validation errors, grain conflicts, modeled, and quarantined rows. Publish per-run reconciliation counts and schema drift alerts.

Required run metadata:
- Run ID
- Input URI and row count
- Source file hash
- Pipeline version
- Spec/Fx configuration version
- Started and completed timestamps

On rerun, replace or upsert by stable invoice grain and delete obsolete records only through the run transaction.

## 11. Testing

Add unit cases for:
- Mixed date formats
- Currency parsing with symbols and suffixes
- Plan, billing, status, payment, and boolean mappings
- Decimal/Fx rounding
- Negative and refunded amounts
- Exact duplicates
- Grain conflicts
- Invalid enum, date, and email values
- MRR monthly/annual conversion
- Account-level churn deduplication
- Region and plan metrics

Add integration cases for reconciliation and rerun idempotency.
