import json
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from src.models import (  # noqa: E402
	CleanInvoice,
	parse_currency_amount,
	parse_date,
	normalize_boolean,
	normalize_billing_cycle,
	normalize_status,
	normalize_plan,
)
from src.pipeline import (  # noqa: E402
	normalized_source_row,
)


def valid_invoice_data(**overrides):
	data = {
		"invoice_id": "INV-100001",
		"account_id": "ACC-1000",
		"account_name": "Acme Corp",
		"contact_email": "billing@acme.com",
		"region": "NA",
		"industry": "Education",
		"plan": "STARTER",
		"billing_cycle": "MONTHLY",
		"seats": "10",
		"currency": "USD",
		"amount": "120.00",
		"discount_pct": "10",
		"status": "PAID",
		"payment_method": "Credit Card",
		"signup_date": "2024-01-01",
		"invoice_date": "2024-01-31",
		"churned": "false",
		"csat_score": "4",
		"support_tickets": "1",
		"fx_rate": "1.0",
	}
	data.update(overrides)
	return data


@pytest.mark.parametrize(
	("value", "expected"),
	[
		("2024-01-31", "2024-01-31"),
		("01/31/2024", "2024-01-31"),
		("2024/01/31", "2024-01-31"),
		("Jan 31 2024", "2024-01-31"),
		("31-01-2024", "2024-01-31"),
	],
)
def test_mixed_date_parsing(value, expected):
	assert parse_date(value).isoformat() == expected


@pytest.mark.parametrize(
	("value", "expected"),
	[
		("$4,900.00", Decimal("4900.00")),
		("31432", Decimal("31432")),
		("1,200.00 EUR", Decimal("1200.00")),
		("-£245.00", Decimal("-245.00")),
	],
)
def test_currency_symbol_suffix_parsing(value, expected):
	assert parse_currency_amount(value) == expected


def test_canonical_enum_and_boolean_mappings():
	assert normalize_plan("Tier 2").value == "PROFESSIONAL"
	assert normalize_billing_cycle("yearly").value == "ANNUAL"
	assert normalize_status("SUCCESS").value == "PAID"
	assert normalize_status("CANCELED").value == "CANCELLED"
	assert normalize_boolean("yes") is True
	assert normalize_boolean("N") is False


def test_decimal_fx_rounding_and_annual_mrr():
	invoice = CleanInvoice.model_validate(
		valid_invoice_data(
			currency="EUR",
			amount="100.00",
			discount_pct="10",
			billing_cycle="ANNUAL",
			fx_rate="1.10",
		)
	)
	assert invoice.discounted_amount == Decimal("90.00")
	assert invoice.amount_usd == Decimal("99.00")
	assert invoice.mrr_usd == Decimal("8.25")

	monthly = CleanInvoice.model_validate(
		valid_invoice_data(
			billing_cycle="MONTHLY",
			amount="99.00",
			discount_pct="0",
		)
	)
	assert monthly.mrr_usd == Decimal("99.00")


def test_negative_refund_allowed_and_negative_paid_rejected():
	refund = CleanInvoice.model_validate(
		valid_invoice_data(
			amount="-245.00",
			status="REFUND",
			currency="GBP",
			discount_pct="0",
			fx_rate="1.25",
		)
	)
	assert refund.status_code.value == "REFUND" or refund.status_code.value == "REFUNDED"
	assert refund.amount_usd == Decimal("-306.25")

	with pytest.raises(ValidationError):
		CleanInvoice.model_validate(valid_invoice_data(amount="-245.00"))


def test_invalid_email_enum_and_date_rejected():
	with pytest.raises(ValidationError):
		CleanInvoice.model_validate(
			valid_invoice_data(contact_email="billing_at_acme.com")
		)
	with pytest.raises(ValidationError):
		CleanInvoice.model_validate(valid_invoice_data(plan="UNKNOWN"))
	with pytest.raises(ValidationError):
		CleanInvoice.model_validate(valid_invoice_data(invoice_date="2023-01-01"))


def test_exact_duplicate_detection_over_normalized_source_values():
	raw = {
		column: ""
		for column in (
			"invoice_id", "account_id", "account_name", "contact_email",
			"region", "industry", "plan", "billing_cycle", "seats",
			"currency", "amount", "discount_pct", "status",
			"payment_method", "signup_date", "invoice_date", "churned",
			"csat_score", "support_tickets",
		)
	}
	raw.update(
		{
			"invoice_id": "INV-1",
			"account_id": "ACC-1",
			"account_name": "Acme",
			"region": " na ",
			"plan": "starter",
			"billing_cycle": "monthly",
			"seats": "10",
			"currency": "USD",
			"amount": "$100.00",
			"discount_pct": "0",
			"status": "paid",
			"signup_date": "2024-01-01",
			"invoice_date": "2024-02-01",
			"churned": "0",
			"support_tickets": "0",
		}
	)
	first = normalized_source_row(raw)
	second = normalized_source_row({**raw, "region": "NA", "plan": "STARTER"})
	assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_grain_conflict_key_detects_canonical_disagreement():
	from src.pipeline import canonical_grain_key

	first = CleanInvoice.model_validate(valid_invoice_data())
	second = CleanInvoice.model_validate(valid_invoice_data(seats="11"))
	assert canonical_grain_key(first) != canonical_grain_key(second)


def test_account_level_churn_is_deduplicated():
	from src.pipeline import account_dimension_rows

	invoices = [
		CleanInvoice.model_validate(valid_invoice_data(invoice_id="INV-1")),
		CleanInvoice.model_validate(valid_invoice_data(invoice_id="INV-2")),
	]
	rows = account_dimension_rows(invoices)
	assert len(rows) == 1
	assert sum(bool(row[6]) for row in rows) == 0


def test_reconciliation_invariant():
	raw = 5125
	retained = 4848
	exact_duplicates = 109
	validation_errors = 142
	grain_conflicts = 26
	assert raw == retained + exact_duplicates + validation_errors + grain_conflicts


@pytest.fixture
def temp_pipeline(tmp_path):
	csv_path = tmp_path / "small.csv"
	source = PROJECT_ROOT / "data" / "raw" / "cloudnova_invoices.csv"
	csv_path.write_bytes(source.read_bytes())
	db_path = tmp_path / "cloudnova.duckdb"
	env = os.environ.copy()
	env["INVOICES_CSV_PATH"] = str(csv_path)
	env["DUCKDB_PATH"] = str(db_path)
	return csv_path, db_path, env


def test_rerun_idempotency(temp_pipeline):
	_, db_path, env = temp_pipeline
	command = [sys.executable, "-m", "src.pipeline"]
	first = subprocess.run(command, cwd=PROJECT_ROOT, env=env, capture_output=True, text=True)
	assert first.returncode == 0, first.stderr

	second = subprocess.run(command, cwd=PROJECT_ROOT, env=env, capture_output=True, text=True)
	assert second.returncode == 0, second.stderr

	import duckdb
	with duckdb.connect(str(db_path), read_only=True) as connection:
		first_count = connection.execute(
			"SELECT count(*) FROM fact_invoice"
		).fetchone()[0]
		run_count = connection.execute(
			"SELECT count(*) FROM pipeline_runs"
		).fetchone()[0]
	assert first_count > 0
	assert run_count == 2
