from __future__ import annotations

import csv
import hashlib
import json
import os
import unicodedata
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import uuid4

import duckdb
import pandas as pd
from pydantic import ValidationError

if __package__:
	from .models import (
		CleanInvoice,
		normalize_billing_cycle,
		normalize_boolean,
		normalize_currency,
		normalize_industry,
		normalize_payment_method,
		normalize_plan,
		normalize_region,
		normalize_status,
		parse_currency_amount,
		parse_date,
		strip_whitespace_control,
	)
else:
	from models import (
		CleanInvoice,
		normalize_billing_cycle,
		normalize_boolean,
		normalize_currency,
		normalize_industry,
		normalize_payment_method,
		normalize_plan,
		normalize_region,
		normalize_status,
		parse_currency_amount,
		parse_date,
		strip_whitespace_control,
	)


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CSV_PATH = PROJECT_ROOT / "data" / "raw" / "cloudnova_invoices.csv"
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "cloudnova.duckdb"
OUTPUT_DIRECTORY = PROJECT_ROOT / "data" / "output"
PIPELINE_VERSION = "1.0.0"

SOURCE_COLUMNS = (
	"invoice_id",
	"account_id",
	"account_name",
	"contact_email",
	"region",
	"industry",
	"plan",
	"billing_cycle",
	"seats",
	"currency",
	"amount",
	"discount_pct",
	"status",
	"payment_method",
	"signup_date",
	"invoice_date",
	"churned",
	"csat_score",
	"support_tickets",
)

CANONICAL_FIELDS = (
	"invoice_id",
	"account_id",
	"account_name",
	"contact_email",
	"region_code",
	"industry",
	"plan_code",
	"billing_cycle_code",
	"seats",
	"currency_code",
	"amount",
	"discount_pct",
	"status_code",
	"payment_method_code",
	"signup_date",
	"invoice_date",
	"churned",
	"csat_score",
	"support_tickets",
)


class ReconciliationError(RuntimeError):
	pass


def utc_now() -> datetime:
	return datetime.now(timezone.utc).replace(tzinfo=None)


def csv_path() -> Path:
	return Path(os.environ.get("INVOICES_CSV_PATH", DEFAULT_CSV_PATH)).expanduser()


def database_path() -> Path:
	return Path(os.environ.get("DUCKDB_PATH", DEFAULT_DATABASE_PATH)).expanduser()


def load_fx_rates() -> dict[str, Decimal]:
	raw_rates = {
		"USD": os.environ.get("FX_USD", "1.0"),
		"EUR": os.environ.get("FX_EUR", "1.10"),
		"GBP": os.environ.get("FX_GBP", "1.25"),
	}
	rates: dict[str, Decimal] = {}
	for currency, raw_rate in raw_rates.items():
		try:
			rate = Decimal(raw_rate.strip())
		except (InvalidOperation, AttributeError) as error:
			raise RuntimeError(f"invalid configured FX rate for {currency}") from error
		if not rate.is_finite() or rate <= 0:
			raise RuntimeError(f"invalid configured FX rate for {currency}")
		rates[currency] = rate
	return rates


def fx_config_version(fx_rates: dict[str, Decimal]) -> str:
	payload = "|".join(
		f"{currency}={fx_rates[currency]}"
		for currency in ("USD", "EUR", "GBP")
	)
	return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
	digest = hashlib.sha256()
	with path.open("rb") as source:
		for chunk in iter(lambda: source.read(1024 * 1024), b""):
			digest.update(chunk)
	return digest.hexdigest()


def normalized_source_row(raw_row: dict[str, str]) -> dict[str, Any]:
	result: dict[str, Any] = {}
	for column in SOURCE_COLUMNS:
		result[column] = strip_whitespace_control(raw_row.get(column))

	for key in ("invoice_id", "account_id", "region", "currency", "status"):
		value = result[key]
		result[key] = value.upper() if value is not None else None

	if result["account_name"] is not None:
		result["account_name"] = result["account_name"].strip()
	if result["contact_email"] is not None:
		result["contact_email"] = result["contact_email"].lower()
	if result["industry"] is not None:
		result["industry"] = result["industry"].title()

	try:
		result["plan"] = normalize_plan(result["plan"]).value
	except (ValueError, Exception):
		result["plan"] = normalize_upper_text(result["plan"])
	try:
		result["billing_cycle"] = normalize_billing_cycle(result["billing_cycle"]).value
	except (ValueError, Exception):
		result["billing_cycle"] = normalize_upper_text(result["billing_cycle"])
	try:
		result["currency"] = normalize_currency(result["currency"]).value
	except (ValueError, Exception):
		result["currency"] = normalize_upper_text(result["currency"])
	try:
		result["status"] = normalize_status(result["status"]).value
	except (ValueError, Exception):
		result["status"] = normalize_upper_text(result["status"])
	try:
		result["payment_method"] = (
			normalize_payment_method(result["payment_method"]).value
			if result["payment_method"] is not None
			else None
		)
	except (ValueError, Exception):
		result["payment_method"] = normalize_upper_text(
			result["payment_method"]
		)

	if result["seats"] is not None:
		result["seats"] = result["seats"].strip()
	if result["csat_score"] is not None:
		result["csat_score"] = result["csat_score"].strip()
	if result["support_tickets"] is not None:
		result["support_tickets"] = result["support_tickets"].strip()

	for key in ("amount", "discount_pct"):
		try:
			parsed = parse_currency_amount(result[key])
			result[key] = format(parsed, "f")
		except (ValueError, InvalidOperation, TypeError):
			result[key] = normalize_upper_text(result[key])

	for key in ("signup_date", "invoice_date"):
		try:
			result[key] = parse_date(result[key]).isoformat()
		except (ValueError, TypeError):
			result[key] = normalize_upper_text(result[key])

	try:
		result["churned"] = str(normalize_boolean(result["churned"])).lower()
	except (ValueError, Exception):
		result["churned"] = normalize_upper_text(result["churned"])

	return result


def normalize_upper_text(value: str | None) -> str | None:
	return value.upper() if value is not None else None


def format_validation_error(error: ValidationError) -> str:
	parts = []
	for item in error.errors():
		location = ".".join(str(part) for part in item["loc"]) or "record"
		parts.append(f"{location}: {item['msg']}")
	return "; ".join(parts)


def model_input(raw_row: dict[str, str], fx_rates: dict[str, Decimal]) -> tuple[dict[str, Any], str | None]:
	currency = strip_whitespace_control(raw_row.get("currency"))
	currency_code = currency.upper() if currency is not None else None

	def optional(key: str) -> str | None:
		value = strip_whitespace_control(raw_row.get(key))
		return value

	model_row: dict[str, Any] = {
		"invoice_id": raw_row.get("invoice_id"),
		"account_id": raw_row.get("account_id"),
		"account_name": raw_row.get("account_name"),
		"contact_email": optional("contact_email"),
		"region": raw_row.get("region"),
		"industry": optional("industry"),
		"plan": raw_row.get("plan"),
		"billing_cycle": raw_row.get("billing_cycle"),
		"seats": optional("seats"),
		"currency": raw_row.get("currency"),
		"amount": raw_row.get("amount"),
		"discount_pct": raw_row.get("discount_pct"),
		"status": raw_row.get("status"),
		"payment_method": optional("payment_method"),
		"signup_date": raw_row.get("signup_date"),
		"invoice_date": raw_row.get("invoice_date"),
		"churned": raw_row.get("churned"),
		"csat_score": optional("csat_score"),
		"support_tickets": optional("support_tickets"),
	}

	if currency_code not in fx_rates:
		return model_row, f"unsupported or missing FX currency: {currency_code or '<missing>'}"
	model_row["fx_rate"] = fx_rates[currency_code]
	return model_row, None


def canonical_grain_key(invoice: CleanInvoice) -> tuple[Any, ...]:
	industry = invoice.industry.value if invoice.industry is not None else None
	payment = (
		invoice.payment_method_code.value
		if invoice.payment_method_code is not None
		else None
	)
	return (
		invoice.invoice_id,
		invoice.account_id,
		invoice.account_name,
		invoice.contact_email,
		invoice.region_code.value,
		industry,
		invoice.plan_code.value,
		invoice.billing_cycle_code.value,
		invoice.seats,
		invoice.currency_code.value,
		invoice.amount,
		invoice.discount_pct,
		invoice.status_code.value,
		payment,
		invoice.signup_date,
		invoice.invoice_date,
		invoice.churned,
		invoice.csat_score,
		invoice.support_tickets,
	)


def quarantine_entry(
	run_id: str,
	ingested_at: datetime,
	source_row_number: int,
	original_row: dict[str, str],
	failure_reason: str,
	failure_detail: str,
) -> tuple[Any, ...]:
	return (
		"cloudnova_invoices",
		source_row_number,
		json.dumps(original_row, ensure_ascii=False),
		failure_reason,
		failure_detail,
		ingested_at,
		run_id,
	)


def create_tables(connection: duckdb.DuckDBPyConnection) -> None:
	connection.execute(
		"""
		CREATE TABLE IF NOT EXISTS pipeline_runs (
			run_id VARCHAR PRIMARY KEY,
			source_file_hash VARCHAR NOT NULL,
			pipeline_version VARCHAR NOT NULL,
			fx_config_version VARCHAR NOT NULL,
			started_at TIMESTAMP NOT NULL,
			completed_at TIMESTAMP
		)
		"""
	)
	connection.execute("DROP TABLE IF EXISTS quarantine")
	connection.execute("DROP TABLE IF EXISTS realized_revenue")
	connection.execute("DROP TABLE IF EXISTS unrealized_revenue")
	connection.execute("DROP TABLE IF EXISTS lost_revenue")
	connection.execute("DROP TABLE IF EXISTS fact_invoice")
	connection.execute("DROP TABLE IF EXISTS dim_account")
	connection.execute("DROP TABLE IF EXISTS dim_calendar")
	connection.execute("DROP TABLE IF EXISTS dim_plan")
	connection.execute("DROP TABLE IF EXISTS dim_status")
	connection.execute("DROP TABLE IF EXISTS dim_region")

	connection.execute(
		"""
		CREATE TABLE quarantine (
			source_table VARCHAR NOT NULL,
			source_row_number INTEGER NOT NULL,
			original_row JSON NOT NULL,
			failure_reason VARCHAR NOT NULL,
			failure_detail VARCHAR NOT NULL,
			ingested_at TIMESTAMP NOT NULL,
			run_id VARCHAR NOT NULL
		)
		"""
	)
	connection.execute(
		"""
		CREATE TABLE dim_region (
			region_key INTEGER PRIMARY KEY,
			region_code VARCHAR NOT NULL UNIQUE,
			region_name VARCHAR NOT NULL
		)
		"""
	)
	connection.execute(
		"""
		CREATE TABLE dim_status (
			status_key INTEGER PRIMARY KEY,
			status_code VARCHAR NOT NULL,
			revenue_class VARCHAR NOT NULL
		)
		"""
	)
	connection.execute(
		"""
		CREATE TABLE dim_plan (
			plan_key INTEGER PRIMARY KEY,
			plan_code VARCHAR NOT NULL UNIQUE,
			plan_name VARCHAR NOT NULL
		)
		"""
	)
	connection.execute(
		"""
		CREATE TABLE dim_calendar (
			date_key INTEGER PRIMARY KEY,
			calendar_date DATE NOT NULL UNIQUE,
			year INTEGER NOT NULL,
			month INTEGER NOT NULL,
			month_name VARCHAR NOT NULL,
			quarter INTEGER NOT NULL,
			gregorian_quarter VARCHAR NOT NULL
		)
		"""
	)
	connection.execute(
		"""
		CREATE TABLE dim_account (
			account_key INTEGER PRIMARY KEY,
			account_id VARCHAR NOT NULL UNIQUE,
			account_name VARCHAR NOT NULL,
			signup_date DATE NOT NULL,
			region_code VARCHAR NOT NULL,
			plan_code VARCHAR NOT NULL,
			churned BOOLEAN NOT NULL,
			csat_score INTEGER
		)
		"""
	)
	connection.execute(
		"""
		CREATE TABLE fact_invoice (
			invoice_id VARCHAR PRIMARY KEY,
			account_key INTEGER NOT NULL,
			region_key INTEGER NOT NULL,
			status_key INTEGER NOT NULL,
			plan_key INTEGER NOT NULL,
			invoice_date_key INTEGER NOT NULL,
			invoice_calendar_date DATE NOT NULL,
			account_id VARCHAR NOT NULL,
			region_code VARCHAR NOT NULL,
			plan_code VARCHAR NOT NULL,
			status_code VARCHAR NOT NULL,
			revenue_class VARCHAR NOT NULL,
			currency_code VARCHAR NOT NULL,
			amount DECIMAL(16,2) NOT NULL,
			discount_pct DECIMAL(5,2) NOT NULL,
			fx_rate DECIMAL(16,8) NOT NULL,
			amount_usd DECIMAL(16,2) NOT NULL,
			mrr_usd DECIMAL(16,2) NOT NULL,
			lost_reason VARCHAR,
			csat_score INTEGER
		)
		"""
	)
	connection.execute(
		"""
		CREATE TABLE realized_revenue AS
		SELECT * FROM fact_invoice WHERE 1 = 0
		"""
	)
	connection.execute(
		"""
		CREATE TABLE unrealized_revenue AS
		SELECT * FROM fact_invoice WHERE 1 = 0
		"""
	)
	connection.execute(
		"""
		CREATE TABLE lost_revenue AS
		SELECT * FROM fact_invoice WHERE 1 = 0
		"""
	)


def account_dimension_rows(invoices: list[CleanInvoice]) -> list[tuple[Any, ...]]:
	by_account: dict[str, list[CleanInvoice]] = defaultdict(list)
	for invoice in invoices:
		by_account[invoice.account_id].append(invoice)

	rows: list[tuple[Any, ...]] = []
	for account_number, (account_id, candidates) in enumerate(
		sorted(by_account.items()),
		start=1,
	):
		latest = max(
			candidates,
			key=lambda item: (item.invoice_date, item.invoice_id),
		)
		churned = any(item.churned for item in candidates)
		rows.append(
			(
				account_number,
				account_id,
				latest.account_name,
				min(item.signup_date for item in candidates),
				latest.region_code.value,
				latest.plan_code.value,
				churned,
				latest.csat_score,
			)
		)
	return rows


def iter_calendar_dates(invoices: list[CleanInvoice]) -> list[date]:
	current = date(2020, 1, 1)
	end = date(2035, 12, 31)
	if invoices:
		signups = [invoice.signup_date for invoice in invoices]
		invoice_dates = [invoice.invoice_date for invoice in invoices]
		current = min(min(signups), date(2020, 1, 1))
		end = max(max(invoice_dates), date(2035, 12, 31))
	dates = []
	while current <= end:
		dates.append(current)
		current += timedelta(days=1)
	return dates


def insert_dimensions_and_facts(
	connection: duckdb.DuckDBPyConnection,
	invoices: list[CleanInvoice],
	fx_rates: dict[str, Decimal],
) -> None:
	region_names = {
		"APAC": "Asia-Pacific",
		"EMEA": "Europe, Middle East and Africa",
		"LATAM": "Latin America",
		"NA": "North America",
	}
	connection.executemany(
		"INSERT INTO dim_region VALUES (?, ?, ?)",
		[
			(index, code, region_names[code])
			for index, code in enumerate(("APAC", "EMEA", "LATAM", "NA"), start=1)
		],
	)

	status_rows = [
		(1, "PAID", "REALIZED"),
		(2, "PENDING", "UNREALIZED"),
		(3, "FAILED", "UNREALIZED"),
		(4, "VOID", "LOST"),
		(5, "CANCELLED", "LOST"),
		(6, "REFUNDED", "LOST"),
		(7, "CHARGED_BACK", "LOST"),
	]
	connection.executemany(
		"INSERT INTO dim_status VALUES (?, ?, ?)",
		status_rows,
	)

	plan_names = {
		"STARTER": "Starter",
		"PROFESSIONAL": "Professional",
		"ENTERPRISE": "Enterprise",
	}
	connection.executemany(
		"INSERT INTO dim_plan VALUES (?, ?, ?)",
		[
			(index, code, plan_names[code])
			for index, code in enumerate(("STARTER", "PROFESSIONAL", "ENTERPRISE"), start=1)
		],
	)

	month_names = (
		"",
		"January",
		"February",
		"March",
		"April",
		"May",
		"June",
		"July",
		"August",
		"September",
		"October",
		"November",
		"December",
	)
	calendar_rows = []
	for calendar_date in iter_calendar_dates(invoices):
		quarter = ((calendar_date.month - 1) // 3) + 1
		calendar_rows.append(
			(
				int(calendar_date.strftime("%Y%m%d")),
				calendar_date,
				calendar_date.year,
				calendar_date.month,
				month_names[calendar_date.month],
				quarter,
				f"Q{quarter}",
			)
		)
	connection.executemany(
		"INSERT INTO dim_calendar VALUES (?, ?, ?, ?, ?, ?, ?)",
		calendar_rows,
	)

	account_rows = account_dimension_rows(invoices)
	connection.executemany(
		"INSERT INTO dim_account VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
		account_rows,
	)
	account_keys = {
		row[1]: row[0]
		for row in account_rows
	}
	region_keys = {"APAC": 1, "EMEA": 2, "LATAM": 3, "NA": 4}
	status_keys = {
		"PAID": 1,
		"PENDING": 2,
		"FAILED": 3,
		"VOID": 4,
		"CANCELLED": 5,
		"REFUNDED": 6,
		"CHARGED_BACK": 7,
	}
	plan_keys = {"STARTER": 1, "PROFESSIONAL": 2, "ENTERPRISE": 3}

	fact_rows = []
	for invoice in invoices:
		lost_reason = (
			invoice.status_code.value
			if invoice.status_code.value
			in {
				"VOID",
				"CANCELLED",
				"REFUNDED",
				"CHARGED_BACK",
			}
			else None
		)
		fact_rows.append(
			(
				invoice.invoice_id,
				account_keys[invoice.account_id],
				region_keys[invoice.region_code.value],
				status_keys[invoice.status_code.value],
				plan_keys[invoice.plan_code.value],
				int(invoice.invoice_date.strftime("%Y%m%d")),
				invoice.invoice_date,
				invoice.account_id,
				invoice.region_code.value,
				invoice.plan_code.value,
				invoice.status_code.value,
				invoice.revenue_class.value,
				invoice.currency_code.value,
				invoice.amount,
				invoice.discount_pct,
				invoice.fx_rate,
				invoice.amount_usd,
				invoice.mrr_usd,
				lost_reason,
				invoice.csat_score,
			)
		)
	connection.executemany(
		"""
		INSERT INTO fact_invoice VALUES (
			?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
		)
		""",
		fact_rows,
	)
	connection.execute(
		"""
		INSERT INTO realized_revenue
		SELECT * FROM fact_invoice WHERE status_code = 'PAID'
		"""
	)
	connection.execute(
		"""
		INSERT INTO unrealized_revenue
		SELECT * FROM fact_invoice
		WHERE status_code IN ('PENDING', 'FAILED')
		"""
	)
	connection.execute(
		"""
		INSERT INTO lost_revenue
		SELECT * FROM fact_invoice
		WHERE status_code IN ('VOID', 'CANCELLED', 'REFUNDED', 'CHARGED_BACK')
		"""
	)


def export_quarantine_csv(connection: duckdb.DuckDBPyConnection) -> None:
	OUTPUT_DIRECTORY.mkdir(parents=True, exist_ok=True)
	rows = connection.execute(
		"""
		SELECT source_table, source_row_number, original_row,
		       failure_reason, failure_detail, ingested_at, run_id
		FROM quarantine
		ORDER BY source_row_number, failure_reason, run_id
		"""
	).fetchall()
	with (OUTPUT_DIRECTORY / "quarantine.csv").open(
		"w",
		encoding="utf-8",
		newline="",
	) as output:
		writer = csv.writer(output)
		writer.writerow(
			[
				"source_table",
				"source_row_number",
				"original_row",
				"failure_reason",
				"failure_detail",
				"ingested_at",
				"run_id",
			]
		)
		for row in rows:
			original_row = row[2]
			if isinstance(original_row, dict):
				original_row = json.dumps(original_row, ensure_ascii=False)
			writer.writerow(
				[
					row[0],
					row[1],
					original_row,
					row[3],
					row[4],
					row[5].isoformat() if isinstance(row[5], datetime) else row[5],
					row[6],
				]
			)


def main() -> None:
	source_path = csv_path()
	if not source_path.is_file():
		raise FileNotFoundError(f"invoice CSV not found: {source_path}")

	fx_rates = load_fx_rates()
	run_id = str(uuid4())
	started_at = utc_now()
	source_hash = sha256_file(source_path)
	fx_version = fx_config_version(fx_rates)

	dataframe = pd.read_csv(
		source_path,
		dtype=str,
		keep_default_na=False,
		encoding="utf-8-sig",
	)
	missing_columns = [column for column in SOURCE_COLUMNS if column not in dataframe.columns]
	if missing_columns:
		raise RuntimeError(f"missing source columns: {', '.join(missing_columns)}")

	raw_rows: list[tuple[int, dict[str, str]]] = []
	for source_row_number, row in enumerate(
		dataframe.to_dict(orient="records"),
		start=1,
	):
		raw_row = {
			column: str(row[column]) if row[column] != "" else ""
			for column in SOURCE_COLUMNS
		}
		raw_rows.append((source_row_number, raw_row))

	deduplicated: list[tuple[int, dict[str, str]]] = []
	exact_duplicate_quarantine: list[tuple[Any, ...]] = []
	seen_fingerprints: dict[str, tuple[int, dict[str, str]]] = {}
	for source_row_number, raw_row in raw_rows:
		normalized = normalized_source_row(raw_row)
		fingerprint = json.dumps(normalized, sort_keys=True, ensure_ascii=False)
		if fingerprint in seen_fingerprints:
			exact_duplicate_quarantine.append(
				quarantine_entry(
					run_id,
					started_at,
					source_row_number,
					raw_row,
					"exact_duplicate",
					"fully matched normalized source values",
				)
			)
			continue
		seen_fingerprints[fingerprint] = (source_row_number, raw_row)
		deduplicated.append((source_row_number, raw_row))

	validated: list[tuple[int, dict[str, str], CleanInvoice]] = []
	validation_quarantine: list[tuple[Any, ...]] = []
	for source_row_number, raw_row in deduplicated:
		model_row, fx_error = model_input(raw_row, fx_rates)
		if fx_error is not None:
			validation_quarantine.append(
				quarantine_entry(
					run_id,
					started_at,
					source_row_number,
					raw_row,
					"validation_error",
					fx_error,
				)
			)
			continue
		try:
			invoice = CleanInvoice.model_validate(model_row)
			validated.append((source_row_number, raw_row, invoice))
		except ValidationError as error:
			validation_quarantine.append(
				quarantine_entry(
					run_id,
					started_at,
					source_row_number,
					raw_row,
					"validation_error",
					format_validation_error(error),
				)
			)

	by_invoice: dict[str, list[tuple[int, dict[str, str], CleanInvoice]]] = defaultdict(list)
	for item in validated:
		by_invoice[item[2].invoice_id].append(item)

	retained: list[CleanInvoice] = []
	grain_conflict_quarantine: list[tuple[Any, ...]] = []
	for invoice_id, candidates in sorted(by_invoice.items()):
		first_key = canonical_grain_key(candidates[0][2])
		if all(canonical_grain_key(item[2]) == first_key for item in candidates):
			retained.append(candidates[0][2])
			continue
		for source_row_number, raw_row, _invoice in candidates:
			grain_conflict_quarantine.append(
				quarantine_entry(
					run_id,
					started_at,
					source_row_number,
					raw_row,
					"grain_conflict",
					f"conflicting valid rows share invoice_id {invoice_id}",
				)
			)

	raw_count = len(raw_rows)
	retained_count = len(retained)
	exact_duplicate_count = len(exact_duplicate_quarantine)
	validation_error_count = len(validation_quarantine)
	grain_conflict_count = len(grain_conflict_quarantine)

	reconciliation = (
		raw_count
		== retained_count
		+ exact_duplicate_count
		+ validation_error_count
		+ grain_conflict_count
	)
	print(
		"Reconciliation invariant: "
		f"raw_rows={raw_count} == retained_clean_rows={retained_count} "
		f"+ exact_duplicate_rows={exact_duplicate_count} "
		f"+ validation_error_rows={validation_error_count} "
		f"+ grain_conflict_rows={grain_conflict_count}"
	)
	if not reconciliation:
		raise ReconciliationError(
			"reconciliation failed: "
			f"{raw_count} != {retained_count} + {exact_duplicate_count} "
			f"+ {validation_error_count} + {grain_conflict_count}"
		)

	database = database_path()
	database.parent.mkdir(parents=True, exist_ok=True)
	OUTPUT_DIRECTORY.mkdir(parents=True, exist_ok=True)
	connection = duckdb.connect(str(database))
	try:
		connection.execute("BEGIN TRANSACTION")
		try:
			create_tables(connection)
			connection.execute(
				"""
				INSERT INTO pipeline_runs
				VALUES (?, ?, ?, ?, ?, NULL)
				""",
				(
					run_id,
					source_hash,
					PIPELINE_VERSION,
					fx_version,
					started_at,
				),
			)
			all_quarantine = (
				exact_duplicate_quarantine
				+ validation_quarantine
				+ grain_conflict_quarantine
			)
			connection.executemany(
				"""
				INSERT INTO quarantine (
					source_table, source_row_number, original_row,
					failure_reason, failure_detail, ingested_at, run_id
				)
				VALUES (?, ?, CAST(? AS JSON), ?, ?, ?, ?)
				""",
				all_quarantine,
			)
			insert_dimensions_and_facts(connection, retained, fx_rates)
			completed_at = utc_now()
			connection.execute(
				"""
				UPDATE pipeline_runs
				SET completed_at = ?
				WHERE run_id = ?
				""",
				[completed_at, run_id],
			)
			connection.execute("COMMIT")
		except Exception:
			connection.execute("ROLLBACK")
			raise

		export_quarantine_csv(connection)
		print(
			f"Modeled invoices: {retained_count}; "
			f"quarantined rows: {len(all_quarantine)}"
		)
	finally:
		connection.close()


if __name__ == "__main__":
	main()
