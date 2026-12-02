# CloudNova Architecture

```mermaid
flowchart LR
    CSV["data/raw/cloudnova_invoices.csv"] --> Pipeline["src/pipeline.py"]

    Pipeline --> Raw["Raw text capture\n(source_row_number + original_row)"]
    Raw --> Normalize["Normalization"]
    Normalize --> Duplicate["Exact normalized deduplication"]
    Duplicate --> Pydantic["src/models.py\nPydantic CleanInvoice validation"]
    Pydantic --> Grain["Invoice grain conflict check"]
    Grain --> DuckDB["DuckDB analytical model"]

    DuckDB --> Quarantine["quarantine"]
    DuckDB --> Dimensions["dim_region\n dim_status\n dim_plan\n dim_calendar\n dim_account"]
    DuckDB --> Facts["fact_invoice\n realized_revenue\n unrealized_revenue\n lost_revenue"]

    Quarantine --> Query["src/query_agent.py"]
    Dimensions --> Query
    Facts --> Query

    Query --> Adapter["LiteLLM adapter"]
    Adapter --> Guardrails["Read-only SQL safety guardrails"]
    Guardrails --> App["python -m app"]
    Guardrails --> Evals["evals/run_evals.py"]

    Pipeline -->|"run metadata + idempotent transaction"| DuckDB
```

## Runtime boundaries

- `src/pipeline.py` captures the CSV strictly as text and preserves raw evidence before normalization.
- `src/models.py` performs Pydantic v2 type, enum, date, email, and financial validation.
- Exact normalized duplicates are quarantined; valid rows that disagree on the same `invoice_id` are all quarantined as a grain conflict.
- DuckDB is the curated analytical store. The NL-query layer is allowed to read only curated dimensions and facts/subsets.
- `src/query_agent.py` uses LiteLLM through `LiteLLMQueryAdapter`, applies SQL allowlisting and safety rejection, and executes at most 100 rows.
- `python -m app` runs the pipeline unless `--skip-pipeline` is supplied and supports single-shot or interactive questions.
- `evals/run_evals.py` verifies stakeholder metrics and an explicit PII boundary case.
