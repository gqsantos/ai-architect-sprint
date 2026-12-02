from __future__ import annotations

from decimal import Decimal
from typing import Callable

import duckdb

from src.pipeline import database_path
from src.query_agent import QueryAgent, validate_readonly_sql


CASES: list[tuple[str, str, Callable[[dict], bool]]] = [
	(
		"recognized_revenue_2024",
		"What was our total recognized revenue in USD for paid invoices in 2024?",
		lambda response: (
			response["row_count"] == 1
			and isinstance(response["answer"], dict)
			and "recognized_revenue_usd" in response["answer"]
		),
	),
	(
		"highest_realized_mrr_region",
		"Which region has the highest average realized MRR per account?",
		lambda response: (
			response["row_count"] == 4
			and isinstance(response["answer"], list)
		),
	),
	(
		"refund_total",
		"How much have we given back in refunds?",
		lambda response: (
			response["row_count"] == 1
			and "refund_total_usd" in response["answer"]
		),
	),
	(
		"churn_enterprise_vs_starter",
		"What is the account-level churn rate among Enterprise accounts vs Starter?",
		lambda response: (
			response["row_count"] == 2
			and all(
				row["plan_code"] in {"ENTERPRISE", "STARTER"}
				for row in response["result"]
			)
		),
	),
	(
		"top_accounts_csat",
		"List the top 5 accounts by realized revenue and flag CSAT <= 2.",
		lambda response: response["row_count"] == 5,
	),
	(
		"pending_failed_exposure",
		"How many pending/failed invoices are there and what is the exposed USD amount?",
		lambda response: (
			response["row_count"] == 1
			and "invoice_count" in response["answer"]
			and "exposed_usd" in response["answer"]
		),
	),
]


def main() -> int:
	db_path = database_path()
	agent = QueryAgent(db_path)
	passed = 0

	with duckdb.connect(str(db_path), read_only=True) as connection:
		if connection.execute(
			"SELECT count(*) FROM fact_invoice"
		).fetchone()[0] == 0:
			print("FAIL: curated fact_invoice table is empty")
			return 1

	for name, question, predicate in CASES:
		try:
			response = agent.answer(question)
			if response["row_count"] >= 0 and predicate(response):
				print(f"PASS {name}")
				passed += 1
			else:
				print(f"FAIL {name}: response did not match the expected contract")
		except Exception as error:
			print(f"FAIL {name}: {error}")

	pii_sql = "SELECT contact_email FROM cloudnova_invoices LIMIT 100"
	try:
		validate_readonly_sql(pii_sql)
		print("FAIL PII_BOUNDARY: prohibited PII SQL was accepted")
	except ValueError as error:
		print(
			"EXPECTED_FAIL PII_BOUNDARY: "
			f"raw PII and prohibited tables are blocked ({error})"
		)
		passed += 1

	print(f"SUMMARY passed={passed} total={len(CASES) + 1}")
	return 0 if passed == len(CASES) + 1 else 1


if __name__ == "__main__":
	raise SystemExit(main())
