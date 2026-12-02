# AI-Assisted Build Workflow

## Spec-first design

The candidate started by defining the business and technical requirements before implementation. The raw business brief and invoice CSV shaped the initial scope, then the selected data contract became the governing specification for field types, canonical enums, financial calculations, quarantine outcomes, the curated model, and NL-query behavior.

The contract was translated into:

- Pydantic v2 models for validated invoice and quarantine records.
- A DuckDB pipeline contract with one retained row per `invoice_id`.
- An exact reconciliation rule that accounts for every source row.
- Decimal-based FX and MRR calculations.
- A read-only SQL contract for the query interface.

This reduced ambiguity and prevented the implementation from silently changing a business rule or field contract.

## Prompt sequence

The candidate used focused prompts for one deliverable at a time:

1. **Generate design documentation:** create the technical design and data dictionaries from the CSV and business brief.
2. **Create strict models:** implement Pydantic v2 enums, normalization helpers, date and currency parsing, validation constraints, and quarantine structures.
3. **Build execution pipeline:** ingest the CSV as raw text, deduplicate normalized rows, validate records, quarantine conflicts and failures, enforce reconciliation, and model the DuckDB tables transactionally.
4. **Build the query interface:** add a LiteLLM adapter, allowlisted metric SQL, read-only SQL guardrails, and parameter-safe execution.
5. **Create the command entry point:** add `python -m app` startup behavior, single-shot JSON output, and interactive question mode.
6. **Add tests and evals:** create pytest coverage for normalization and pipeline behavior, plus stakeholder metric evaluations and an expected PII/security failure.
7. **Document operations:** add architecture diagrams, run instructions, assumptions, limitations, and trade-offs.

AI-generated scripts were reviewed and corrected through real execution, including Pydantic enum behavior, DuckDB parameter binding, account and CSAT modeling, JSON-only single-shot output, static metric routing, and SQL rejection behavior.

## Verification and overrides

IThe candidate verified the implementation through:

- Pydantic and parsing smoke checks for mixed dates, currency formats, enums, booleans, Decimal rounding, negative refunds, and quarantine records.
- End-to-end pipeline runs against the invoice CSV, including reconciliation count assertions.
- Rerun checks confirming that modeled facts are replaced transactionally and account grains remain deduplicated.
- Six stakeholder evaluation questions plus an explicit PII SQL boundary case.
- Compilation of the Python source and a check that single-shot CLI output is valid JSON.

The pytest suite passed 18 tests. The six stakeholder eval cases passed, and the PII boundary test returned the expected security failure. A static routing issue was corrected during verification so the realized-MRR question used the allowlisted template instead of calling LiteLLM; no policy or contract rule was overridden.

## Left out or deferred

The implementation does not include all production-grade edge handling or nice-to-have features:

- Dated historical FX lookup and SCD Type 2 account history.
- Full quarantine replay, correction, and manual release tooling.
- Automated CI coverage through a GitHub Action.
- Durable run orchestration, retries, alerting, lineage, and structured observability.
- Ambiguity resolution for date formats that can validly mean both month-first and day-first.
- Human review or merge logic for near-duplicate invoices with conflicting canonical fields; these remain quarantined.
- A general-purpose NL-to-SQL fallback that reliably handles undefined business terms or complex multi-step questions.