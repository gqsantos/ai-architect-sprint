Architecture Specifications for CloudNova SaaS Invoice Data Pipeline and Query Agent

A. Layers:
    Raw:
    - Store CSV data as text
    Clean
    - Prepare data for Normalization
    - Standardize formats
        - Dates should be in YYYY-MM-DD
        - Monetary amounts shoud be in Decimal (16,2)
        - Treat empty strings as null
        - Remove hidden characters and extra spaces
        - Standardize booleans true/false
        - Standardize dimension values (i.e. Status, Billing Cycle)
        - Mask personal data (if applicable)
        - Standardize universal codes(i.e. currency codes, country codes)
    - Perform deduplication of fully-matched rows
    - Place all anti-pattern records into a quarantine file

    Curate
    - Normalize layer
    - Invoice Level grain
    - Create the following fact tables
        - Realized_revenue: This covers all full paid invoices
        - Unrealized_revenue: This will cover all pending and failed/error invoices
        - Lost_revenue: All void, cancelled, refunded invoices 
    - Dimensions
        - regions
        - status
        - calendar (generate calendar with year, month, day and gregorian quarter)

B. Customer Metrics:
    Use these to seed your eval cases (and your NL-query / RAG test questions):

    1. "What was our total recognized revenue in USD for paid invoices in 2024?"
    2. "Which region has the highest average MRR per account?"
    3. "How much have we given back in refunds?"
    4. "What's the churn rate among Enterprise accounts vs Starter?"
    5. "List the top 5 accounts by revenue, and flag any with CSAT ≤ 2."
    6. "How many invoices are stuck in pending/failed and what's the exposed $?"

C. Build a cleaning-and-modeling pipeline plus a natural-language-to-query layer.
    - Write a spec for the cleaned schema (types, constraints, dedup rules, category/status normalization, date parsing, FX→USD, MRR derivation per BUSINESS_CONTEXT.md).
    - Have AI generate the transformation code (pandas/Polars/PySpark/dbt/SQL — your call) from that spec.
    - Expose a natural-language question interface that translates a question into a query over the cleaned data and returns the answer with the generated query shown.
    - Correctly answering the revenue/MRR/churn stakeholder questions in BUSINESS_CONTEXT.md is the bar here — that&#39;s where the business logic gets
tested.