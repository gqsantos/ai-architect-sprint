from __future__ import annotations

import json
import os
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "cloudnova.duckdb"
MAX_RESULT_ROWS = 100

CURATED_TABLES = {
	"fact_invoice",
	"realized_revenue",
	"unrealized_revenue",
	"lost_revenue",
	"dim_region",
	"dim_status",
	"dim_plan",
	"dim_calendar",
	"dim_account",
}

BLOCKED_TABLES = {
	"quarantine",
	"cloudnova_invoices",
	"pipeline_runs",
	"employee",
	"employee_clean",
	"pto",
	"pto_clean",
}


TEMPLATES: dict[str, str] = {
	"paid_revenue_2024": """
SELECT COALESCE(ROUND(SUM(amount_usd), 2), 0) AS recognized_revenue_usd
FROM realized_revenue
WHERE invoice_calendar_date >= DATE '2024-01-01'
  AND invoice_calendar_date < DATE '2025-01-01'
""".strip(),
	"avg_mrr_by_region": """
SELECT r.region_code,
       ROUND(SUM(f.mrr_usd) / NULLIF(COUNT(DISTINCT f.account_id), 0), 2) AS avg_mrr_per_account
FROM realized_revenue f
JOIN dim_region r ON r.region_code = f.region_code
GROUP BY r.region_code
ORDER BY avg_mrr_per_account DESC
""".strip(),
	"refund_total": """
SELECT COALESCE(ROUND(SUM(ABS(amount_usd)), 2), 0) AS refund_total_usd
FROM lost_revenue
WHERE lost_reason = 'REFUNDED'
""".strip(),
	"churn_by_plan": """
SELECT plan_code,
       COUNT(DISTINCT account_id) AS plan_accounts,
       COUNT(DISTINCT account_id) FILTER (WHERE churned = TRUE) AS churned_accounts,
       ROUND(
           COUNT(DISTINCT account_id) FILTER (WHERE churned = TRUE)
           * 1.0 / NULLIF(COUNT(DISTINCT account_id), 0),
           4
       ) AS churn_rate
FROM dim_account
WHERE plan_code IN ('ENTERPRISE', 'STARTER')
GROUP BY plan_code
ORDER BY plan_code
""".strip(),
	"top_accounts_csat": """
SELECT f.account_id,
       a.account_name,
       ROUND(SUM(f.amount_usd), 2) AS revenue_usd,
       a.csat_score,
       (a.csat_score <= 2) AS low_csat
FROM realized_revenue f
JOIN dim_account a ON a.account_id = f.account_id
GROUP BY f.account_id, a.account_name, a.csat_score
ORDER BY revenue_usd DESC
LIMIT 5
""".strip(),
	"pending_failed_exposure": """
SELECT COUNT(*) AS invoice_count,
       COALESCE(ROUND(SUM(amount_usd), 2), 0) AS exposed_usd
FROM unrealized_revenue
""".strip(),
}


class LiteLLMQueryAdapter:
	"""Vendor-isolated LiteLLM adapter for OpenRouter-backed SQL generation."""

	def __init__(self) -> None:
		self.api_key = os.environ.get("OPENROUTER_API_KEY")
		self.model = os.environ.get(
			"OPENROUTER_MODEL",
			"openrouter/anthropic/claude-3.5-sonnet",
		)

	def generate_sql(self, question: str) -> str:
		if not self.api_key:
			raise RuntimeError(
				"OPENROUTER_API_KEY is required for LLM-generated SQL"
			)

		try:
			from litellm import completion
		except ImportError as error:
			raise RuntimeError("litellm is required for the NL query adapter") from error

		prompt = f"""
Return exactly one read-only DuckDB SQL SELECT statement. Do not add explanation,
code fences, comments, semicolons, DDL, DML, or transaction statements.

Allowed tables only:
fact_invoice, realized_revenue, unrealized_revenue, lost_revenue,
dim_region, dim_status, dim_plan, dim_calendar, dim_account.

Column notes:
- fact_invoice and revenue subsets have invoice_calendar_date, account_id,
  region_code, plan_code, status_code, revenue_class, amount_usd, mrr_usd,
  csat_score, lost_reason.
- dim_account has account_id, account_name, signup_date, region_code, plan_code,
  churned, csat_score.
- dim_calendar has calendar_date, year, month, month_name, quarter,
  gregorian_quarter.
- dim_region has region_code and region_name.

Use parameter placeholders ("?") for user-provided values where appropriate.
End the statement with LIMIT 100 unless it already has a LIMIT <= 100.

Question: {question}
""".strip()
		response = completion(
			model=self.model,
			api_key=self.api_key,
			messages=[
				{
					"role": "system",
					"content": "Generate only audited read-only DuckDB SQL.",
				},
				{"role": "user", "content": prompt},
			],
			temperature=0,
		)
		content = response["choices"][0]["message"]["content"]
		if isinstance(content, list):
			content = "".join(
				part.get("text", "")
				for part in content
				if isinstance(part, dict)
			)
		sql = str(content).strip()
		if sql.startswith("```"):
			sql = re.sub(r"^```(?:sql)?\s*", "", sql, flags=re.IGNORECASE)
			sql = re.sub(r"\s*```$", "", sql)
		return sql.strip()


def database_path() -> Path:
	return Path(os.environ.get("DUCKDB_PATH", DEFAULT_DATABASE_PATH)).expanduser()


def _strip_sql_limit(sql: str) -> str:
	match = re.search(r"\blimit\s+(\d+)\s*$", sql, flags=re.IGNORECASE)
	if match:
		limit = int(match.group(1))
		if limit > MAX_RESULT_ROWS:
			return re.sub(
				r"\blimit\s+\d+\s*$",
				"LIMIT 100",
				sql,
				flags=re.IGNORECASE,
			)
		return sql
	return f"{sql.rstrip().rstrip(';')} LIMIT 100"


def validate_readonly_sql(sql: str) -> str:
	cleaned = sql.strip()
	if not cleaned:
		raise ValueError("generated SQL is empty")
	if ";" in cleaned:
		raise ValueError("multi-statement SQL and semicolons are prohibited")
	if "--" in cleaned or "/*" in cleaned or "*/" in cleaned:
		raise ValueError("SQL comments are prohibited")

	blocked_pattern = re.compile(
		r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|PRAGMA|ATTACH|COPY|"
		r"TRUNCATE|MERGE|CALL|EXEC|EXECUTE|VACUUM)\b",
		re.IGNORECASE,
	)
	if blocked_pattern.search(cleaned):
		raise ValueError("only read-only SELECT statements are allowed")
	if not re.match(r"^(SELECT|WITH)\b", cleaned, flags=re.IGNORECASE):
		raise ValueError("query must begin with SELECT or WITH")

	lower = cleaned.lower()
	for table in BLOCKED_TABLES:
		if re.search(rf"\b{re.escape(table)}\b", lower):
			raise ValueError(f"access to prohibited table '{table}' is not allowed")

	cte_names = set(
		re.findall(
			r"\b(?:with|,)\s*([a-z_][a-z0-9_]*)\s+as\s*\(",
			lower,
		)
	)
	referenced_tables = set(
		re.findall(
			r"\b(?:from|join)\s+(?:only\s+)?([a-z_][a-z0-9_]*)",
			lower,
		)
	)
	for table in referenced_tables:
		if table not in CURATED_TABLES and table not in cte_names:
			raise ValueError(f"unapproved table '{table}'")

	return _strip_sql_limit(cleaned)


def route_template(question: str) -> str | None:
	text = question.lower()
	if (
		"recognized revenue" in text
		or ("paid" in text and "2024" in text)
		or "revenue 2024" in text
	):
		return "paid_revenue_2024"
	if (
		("average" in text and "mrr" in text)
		or "avg mrr" in text
		or "highest mrr" in text
	):
		return "avg_mrr_by_region"
	if "refund" in text or "given back" in text:
		return "refund_total"
	if "churn" in text and ("enterprise" in text or "starter" in text or "plan" in text):
		return "churn_by_plan"
	if (
		("top 5" in text or "top five" in text)
		and ("account" in text or "revenue" in text)
	):
		return "top_accounts_csat"
	if (
		"pending" in text
		or "failed" in text
		or "stuck" in text
		or "exposed" in text
	):
		return "pending_failed_exposure"
	return None


def _serialize(value: Any) -> Any:
	if isinstance(value, Decimal):
		return format(value, "f")
	if hasattr(value, "isoformat"):
		return value.isoformat()
	if isinstance(value, bytes):
		return value.decode("utf-8", errors="replace")
	return value


class QueryAgent:
	def __init__(self, db_path: Path | None = None) -> None:
		self.database_path = db_path or database_path()
		self.llm = LiteLLMQueryAdapter()

	def execute_sql(
		self,
		sql: str,
		params: tuple[Any, ...] = (),
	) -> tuple[list[dict[str, Any]], str]:
		executed_sql = validate_readonly_sql(sql)
		connection = duckdb.connect(str(self.database_path), read_only=True)
		try:
			cursor = connection.execute(executed_sql, params)
			columns = [description[0] for description in cursor.description]
			rows = cursor.fetchmany(MAX_RESULT_ROWS)
		finally:
			connection.close()

		result = [
			{
				column: _serialize(value)
				for column, value in zip(columns, row, strict=True)
			}
			for row in rows
		]
		return result, executed_sql

	def answer(self, question: str) -> dict[str, Any]:
		template_name = route_template(question)
		assumptions: list[str] = []

		if template_name is not None:
			generated_sql = TEMPLATES[template_name]
			params: tuple[Any, ...] = ()
			if template_name == "paid_revenue_2024":
				assumptions.append(
					"Calendar year 2024 is based on invoice_calendar_date "
					"and recognized revenue is limited to PAID invoices."
				)
			elif template_name == "avg_mrr_by_region":
				assumptions.append(
					"Average MRR per account uses realized invoices only "
					"and distinct accounts in each region."
				)
			elif template_name == "refund_total":
				assumptions.append(
					"Refund total uses the absolute value of REFUNDED lost-revenue invoices."
				)
			elif template_name == "churn_by_plan":
				assumptions.append(
					"Churn is account-level and excludes plans other than STARTER and ENTERPRISE."
				)
			elif template_name == "top_accounts_csat":
				assumptions.append(
					"Top accounts are ranked by realized revenue and CSAT is from the account dimension."
				)
			else:
				assumptions.append(
					"Pending and failed exposure is the net amount_usd for unrealized invoices."
				)
		else:
			try:
				generated_sql = self.llm.generate_sql(question)
				params = ()
			except RuntimeError as error:
				return {
					"answer": str(error),
					"generated_sql": "",
					"result": [],
					"assumptions": [
						"An LLM is required for this unsupported or general question."
					],
					"row_count": 0,
				}

		try:
			result, executed_sql = self.execute_sql(generated_sql, params)
		except (ValueError, RuntimeError, duckdb.Error) as error:
			return {
				"answer": f"Query rejected: {error}",
				"generated_sql": generated_sql,
				"result": [],
				"assumptions": assumptions,
				"row_count": 0,
			}

		if not result:
			answer: str | list[dict[str, Any]] = "No matching data"
		elif len(result) == 1:
			answer = result[0]
		else:
			answer = result

		return {
			"answer": answer,
			"generated_sql": executed_sql,
			"result": result,
			"assumptions": assumptions,
			"row_count": len(result),
		}
