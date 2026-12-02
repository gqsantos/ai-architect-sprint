# CloudNova Data Dictionary

## Source table: `cloudnova_invoices`

Source: `data/raw/cloudnova_invoices.csv`

| Source field | Clean field | Data type | Required | Canonicalization and validation |
|---|---|---|---|---|
| invoice_id | invoice_id | VARCHAR | Yes | Regex `^INV-[0-9]+$`; primary grain |
| account_id | account_id | VARCHAR | Yes | Regex `^ACC-[0-9]+$` |
| account_name | account_name | VARCHAR | Yes | Trim control characters and surrounding whitespace |
| contact_email | contact_email | VARCHAR or NULL | No | Lowercase; valid values match a basic email pattern; invalid non-empty values quarantine |
| region | region_code | ENUM | Yes | APAC, EMEA, LATAM, NA |
| industry | industry | ENUM or NULL | No | Education, Energy, Fintech, Gaming, Healthcare, Logistics, Manufacturing, Media, Retail, Travel |
| plan | plan_code | ENUM | Yes | STARTER, PROFESSIONAL, ENTERPRISE |
| billing_cycle | billing_cycle_code | ENUM | Yes | MONTHLY, ANNUAL |
| seats | seats | INTEGER | Yes | Positive integer |
| currency | currency_code | ENUM | Yes | USD, EUR, GBP |
| amount | amount | DECIMAL(16,2) | Yes | Strip symbols, separators, and currency suffix before decimal conversion |
| discount_pct | discount_pct | DECIMAL(5,2) | Yes | Range 0-100 |
| status | status_code | ENUM | Yes | PAID, PENDING, FAILED, LOST |
| payment_method | payment_method_code | ENUM or NULL | No | CREDIT_CARD, ACH, WIRE, INVOICE |
| signup_date | signup_date | DATE | Yes | Parse supported formats and output `YYYY-MM-DD` |
| invoice_date | invoice_date | DATE | Yes | Parse supported formats; must not precede signup date |
| churned | churned | BOOLEAN | Yes | True: 1/TRUE/Y/YES; false: 0/FALSE/N/NO |
| csat_score | csat_score | INTEGER or NULL | No | Range 1-5 |
| support_tickets | support_tickets | INTEGER | Yes | Greater than or equal to 0 |

## Clean table: `invoice_clean`

One row per invoice.

| Field | Data type | Constraints / business rule |
|---|---|---|
| invoice_id | VARCHAR | Primary key; non-null |
| account_id | VARCHAR | Foreign key to `dim_account.account_id` |
| account_name | VARCHAR | Non-null |
| contact_email | VARCHAR or NULL | Optional PII |
| region_code | VARCHAR | One of APAC, EMEA, LATAM, NA |
| industry | VARCHAR or NULL | Controlled industry list |
| plan_code | VARCHAR | STARTER, PROFESSIONAL, ENTERPRISE |
| billing_cycle_code | VARCHAR | MONTHLY, ANNUAL |
| seats | INTEGER | > 0 |
| currency_code | VARCHAR | USD, EUR, GBP |
| amount | DECIMAL(16,2) | Source amount after parsing and before discount/Fx |
| discount_pct | DECIMAL(5,2) | 0-100 |
| status_code | VARCHAR | PAID, PENDING, FAILED, LOST |
| revenue_class | VARCHAR | REALIZED, UNREALIZED, LOST |
| payment_method_code | VARCHAR or NULL | CREDIT_CARD, ACH, WIRE, INVOICE |
| signup_date | DATE | Non-null |
| invoice_date | DATE | Non-null; >= signup_date |
| churned | BOOLEAN | Account churn indicator |
| csat_score | INTEGER or NULL | 1-5 |
| support_tickets | INTEGER | >= 0 |
| amount_usd | DECIMAL(16,2) | Discounted source amount converted to USD |
| mrr_usd | DECIMAL(16,2) | MONTHLY = amount_usd; ANNUAL = amount_usd / 12 |

## Curated fact: `fact_invoice`

One row per invoice. Derived analytical grain.

| Field | Data type | Description |
|---|---|---|
| invoice_id | VARCHAR | Invoice surrogate business key |
| account_key | BIGINT | Foreign key to `dim_account` |
| region_key | BIGINT | Foreign key to `dim_region` |
| plan_key | BIGINT | Foreign key to `dim_plan` |
| status_key | BIGINT | Foreign key to `dim_status` |
| invoice_date_key | INTEGER | Foreign key to `dim_calendar.date_key` |
| invoice_date | DATE | Signed or source invoice date |
| currency_code | VARCHAR | Source currency |
| amount_source | DECIMAL(16,2) | Parsed gross amount |
| discount_pct | DECIMAL(5,2) | Applied discount |
| fx_rate_to_usd | DECIMAL(16,8) | Configured rate for `(currency_code, invoice_date)` |
| amount_usd | DECIMAL(16,2) | Recognized, exposed, or lost signed amount |
| mrr_usd | DECIMAL(16,2) | Monthly-recurring-equivalent amount |

## Revenue fact views

### `realized_revenue`

Subset of `fact_invoice` where `status_code = 'PAID'`.

| Field | Data type | Definition |
|---|---|---|
| invoice_id | VARCHAR | Invoice key |
| invoice_date | DATE | Recognition date |
| account_id | VARCHAR | Recognized revenue account |
| region_code | VARCHAR | Account region |
| plan_code | VARCHAR | Account plan |
| amount_usd | DECIMAL(16,2) | Net USD recognized amount |
| mrr_usd | DECIMAL(16,2) | Monthly-recurring-equivalent amount |

### `unrealized_revenue`

Subset of `fact_invoice` where `status_code IN ('PENDING', 'FAILED')`.

| Field | Data type | Definition |
|---|---|---|
| invoice_id | VARCHAR | Invoice key |
| account_id | VARCHAR | Exposed account |
| region_code | VARCHAR | Account region |
| status_code | VARCHAR | PENDING or FAILED |
| amount_usd | DECIMAL(16,2) | Potential net USD exposure |

### `lost_revenue`

Subset of `fact_invoice` where `status_code = 'LOST'`.

| Field | Data type | Definition |
|---|---|---|
| invoice_id | VARCHAR | Invoice key |
| account_id | VARCHAR | Lost-revenue account |
| status_code | VARCHAR | LOST |
| lost_reason | VARCHAR | REFUNDED, VOID, CANCELLED, or CHARGED_BACK |
| amount_usd | DECIMAL(16,2) | Signed lost or refunded amount |

## Dimensions

### `dim_region`

| Field | Data type | Description |
|---|---|---|
| region_key | INTEGER | Surrogate primary key |
| region_code | VARCHAR | APAC, EMEA, LATAM, NA |
| region_name | VARCHAR | Optional display name |

### `dim_status`

| Field | Data type | Description |
|---|---|---|
| status_key | INTEGER | Surrogate primary key |
| status_code | VARCHAR | PAID, PENDING, FAILED, LOST |
| revenue_class | VARCHAR | REALIZED, UNREALIZED, LOST |

### `dim_plan`

| Field | Data type | Description |
|---|---|---|
| plan_key | INTEGER | Surrogate primary key |
| plan_code | VARCHAR | STARTER, PROFESSIONAL, ENTERPRISE |
| plan_name | VARCHAR | Display label |

### `dim_account`

| Field | Data type | Description |
|---|---|---|
| account_key | INTEGER | Surrogate primary key |
| account_id | VARCHAR | Account business key |
| account_name | VARCHAR | Account display name |
| signup_date | DATE | Earliest/authoritative signup date |
| region_code | VARCHAR | Account region |
| plan_code | VARCHAR | Latest/authoritative account plan |
| churned | BOOLEAN | True if the account is churned |

### `dim_calendar`

| Field | Data type | Description |
|---|---|---|
| date_key | INTEGER | `YYYYMMDD` key |
| calendar_date | DATE | Gregorian date |
| year | INTEGER | Calendar year |
| month | INTEGER | 1-12 |
| month_name | VARCHAR | Calendar month name |
| quarter | INTEGER | 1-4 |
| gregorian_quarter | VARCHAR | `Q1`-`Q4` |

## Quarantine table

| Field | Data type | Description |
|---|---|---|
| quarantine_id | UUID | Stable quarantine record identifier |
| run_id | UUID | Pipeline run identifier |
| source_table | VARCHAR | Source table or file name |
| source_row_number | INTEGER | 1-based data-row location |
| original_row | JSON | Original source values |
| failure_reason | VARCHAR | `exact_duplicate`, `validation_error`, or `grain_conflict` |
| failure_detail | VARCHAR | Parsing or validation detail |
| ingested_at | TIMESTAMP | Run ingestion timestamp |
