from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from enum import Enum
from typing import Annotated, Any
from uuid import UUID
import re
import unicodedata

from pydantic import (
	AliasChoices,
	BaseModel,
	ConfigDict,
	Field,
	StringConstraints,
	computed_field,
	model_validator,
)


NonEmptyString = Annotated[
	str,
	StringConstraints(strict=True, strip_whitespace=True, min_length=1),
]
PositiveInt = Annotated[int, Field(strict=True, gt=0)]
NonNegativeInt = Annotated[int, Field(strict=True, ge=0)]
DiscountPct = Annotated[Decimal, Field(ge=Decimal("0"), le=Decimal("100"))]


class RegionCode(str, Enum):
	APAC = "APAC"
	EMEA = "EMEA"
	LATAM = "LATAM"
	NA = "NA"


class Industry(str, Enum):
	EDUCATION = "Education"
	ENERGY = "Energy"
	FINTECH = "Fintech"
	GAMING = "Gaming"
	HEALTHCARE = "Healthcare"
	LOGISTICS = "Logistics"
	MANUFACTURING = "Manufacturing"
	MEDIA = "Media"
	RETAIL = "Retail"
	TRAVEL = "Travel"


class PlanCode(str, Enum):
	STARTER = "STARTER"
	PROFESSIONAL = "PROFESSIONAL"
	ENTERPRISE = "ENTERPRISE"


class BillingCycleCode(str, Enum):
	MONTHLY = "MONTHLY"
	ANNUAL = "ANNUAL"


class CurrencyCode(str, Enum):
	USD = "USD"
	EUR = "EUR"
	GBP = "GBP"


class StatusCode(str, Enum):
	PAID = "PAID"
	PENDING = "PENDING"
	FAILED = "FAILED"
	VOID = "VOID"
	CANCELLED = "CANCELLED"
	REFUNDED = "REFUNDED"
	CHARGED_BACK = "CHARGED_BACK"


class RevenueClass(str, Enum):
	REALIZED = "REALIZED"
	UNREALIZED = "UNREALIZED"
	LOST = "LOST"


class PaymentMethodCode(str, Enum):
	CREDIT_CARD = "CREDIT_CARD"
	ACH = "ACH"
	WIRE = "WIRE"
	INVOICE = "INVOICE"


class QuarantineFailureReason(str, Enum):
	EXACT_DUPLICATE = "exact_duplicate"
	VALIDATION_ERROR = "validation_error"
	GRAIN_CONFLICT = "grain_conflict"


def strip_whitespace_control(value: Any) -> str | None:
	if value is None:
		return None
	text = str(value).strip()
	text = "".join(
		char for char in text
		if not unicodedata.category(char).startswith("C")
	)
	text = text.strip()
	return text or None


def normalize_optional_text(value: Any) -> str | None:
	return strip_whitespace_control(value)


def normalize_upper(value: Any) -> str | None:
	text = strip_whitespace_control(value)
	return text.upper() if text is not None else None


def normalize_region(value: Any) -> RegionCode:
	text = normalize_upper(value)
	if text is None:
		raise ValueError("region_code is required")
	return RegionCode(text)


def normalize_industry(value: Any) -> Industry | None:
	text = strip_whitespace_control(value)
	if text is None:
		return None
	return Industry(text.title())


def normalize_plan(value: Any) -> PlanCode:
	text = normalize_upper(value)
	if text is None:
		raise ValueError("plan_code is required")
	mappings = {
		"STARTER": PlanCode.STARTER,
		"START": PlanCode.STARTER,
		"TIER 1": PlanCode.STARTER,
		"TIER1": PlanCode.STARTER,
		"PRO": PlanCode.PROFESSIONAL,
		"PROFESSIONAL": PlanCode.PROFESSIONAL,
		"TIER 2": PlanCode.PROFESSIONAL,
		"TIER2": PlanCode.PROFESSIONAL,
		"ENTERPRISE": PlanCode.ENTERPRISE,
		"ENT": PlanCode.ENTERPRISE,
		"TIER 3": PlanCode.ENTERPRISE,
		"TIER3": PlanCode.ENTERPRISE,
	}
	if text not in mappings:
		raise ValueError(f"invalid plan value: {text}")
	return mappings[text]


def normalize_billing_cycle(value: Any) -> BillingCycleCode:
	text = normalize_upper(value)
	if text is None:
		raise ValueError("billing_cycle_code is required")
	mappings = {
		"MONTHLY": BillingCycleCode.MONTHLY,
		"MONTH": BillingCycleCode.MONTHLY,
		"ANNUAL": BillingCycleCode.ANNUAL,
		"ANNUALLY": BillingCycleCode.ANNUAL,
		"YEARLY": BillingCycleCode.ANNUAL,
		"YEAR": BillingCycleCode.ANNUAL,
	}
	if text not in mappings:
		raise ValueError(f"invalid billing_cycle value: {text}")
	return mappings[text]


def normalize_currency(value: Any) -> CurrencyCode:
	text = normalize_upper(value)
	if text is None:
		raise ValueError("currency_code is required")
	return CurrencyCode(text)


def normalize_status(value: Any) -> StatusCode:
	text = normalize_upper(value)
	if text is None:
		raise ValueError("status_code is required")
	text = text.replace(" ", "_").replace("-", "_")
	mappings = {
		"PAID": StatusCode.PAID,
		"COMPLETE": StatusCode.PAID,
		"COMPLETED": StatusCode.PAID,
		"SUCCESS": StatusCode.PAID,
		"PENDING": StatusCode.PENDING,
		"AWAITING": StatusCode.PENDING,
		"IN_REVIEW": StatusCode.PENDING,
		"FAILED": StatusCode.FAILED,
		"FAILURE": StatusCode.FAILED,
		"ERROR": StatusCode.FAILED,
		"DECLINED": StatusCode.FAILED,
		"VOID": StatusCode.VOID,
		"CANCELED": StatusCode.CANCELLED,
		"CANCELLED": StatusCode.CANCELLED,
		"REFUND": StatusCode.REFUNDED,
		"REFUNDED": StatusCode.REFUNDED,
		"CHARGED_BACK": StatusCode.CHARGED_BACK,
	}
	if text not in mappings:
		raise ValueError(f"invalid status value: {text}")
	return mappings[text]


def normalize_payment_method(value: Any) -> PaymentMethodCode | None:
	text = normalize_upper(value)
	if text is None:
		return None
	text = text.replace(" ", "_")
	mappings = {
		"CREDIT_CARD": PaymentMethodCode.CREDIT_CARD,
		"ACH": PaymentMethodCode.ACH,
		"WIRE": PaymentMethodCode.WIRE,
		"WIRE_TRANSFER": PaymentMethodCode.WIRE,
		"INVOICE": PaymentMethodCode.INVOICE,
	}
	if text not in mappings:
		raise ValueError(f"invalid payment_method value: {text}")
	return mappings[text]


def normalize_boolean(value: Any) -> bool:
	if isinstance(value, bool):
		return value
	text = strip_whitespace_control(value)
	if text is None:
		raise ValueError("boolean value is required")
	text = text.lower()
	if text in {"1", "true", "yes", "y"}:
		return True
	if text in {"0", "false", "no", "n"}:
		return False
	raise ValueError(f"invalid boolean value: {text}")


def parse_date(value: Any) -> date:
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	text = strip_whitespace_control(value)
	if text is None:
		raise ValueError("date is required")

	formats = (
		"%Y-%m-%d",
		"%m/%d/%Y",
		"%Y/%m/%d",
		"%b %d %Y",
		"%B %d %Y",
		"%d-%m-%Y",
		"%d/%m/%Y",
	)
	for date_format in formats:
		try:
			return datetime.strptime(text, date_format).date()
		except ValueError:
			continue
	raise ValueError(f"invalid date value: {text}")


def parse_decimal(value: Any) -> Decimal:
	if isinstance(value, float):
		raise TypeError("binary floats are not allowed")
	if isinstance(value, Decimal):
		parsed = value
	elif isinstance(value, int):
		parsed = Decimal(value)
	else:
		text = strip_whitespace_control(value)
		if text is None:
			raise ValueError("decimal value is required")
		cleaned = text.replace("$", "").replace("£", "").replace("€", "")
		cleaned = re.sub(r"\b(?:USD|EUR|GBP)\b", "", cleaned, flags=re.IGNORECASE)
		cleaned = cleaned.replace(",", "").replace(" ", "")
		try:
			parsed = Decimal(cleaned)
		except InvalidOperation as error:
			raise ValueError(f"invalid decimal value: {text}") from error
	if not parsed.is_finite():
		raise ValueError("decimal value must be finite")
	return parsed


def parse_currency_amount(value: Any) -> Decimal:
	return parse_decimal(value)


def validate_email(value: Any) -> str | None:
	text = strip_whitespace_control(value)
	if text is None:
		return None
	email = text.lower()
	if not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+", email):
		raise ValueError(f"invalid email value: {text}")
	return email


def normalize_email(value: Any) -> str | None:
	return validate_email(value)


def normalize_region_code(value: Any) -> RegionCode:
	return normalize_region(value)


def normalize_plan_code(value: Any) -> PlanCode:
	return normalize_plan(value)


def normalize_billing_cycle_code(value: Any) -> BillingCycleCode:
	return normalize_billing_cycle(value)


def normalize_currency_code(value: Any) -> CurrencyCode:
	return normalize_currency(value)


def normalize_status_code(value: Any) -> StatusCode:
	return normalize_status(value)


def normalize_payment_method_code(value: Any) -> PaymentMethodCode | None:
	return normalize_payment_method(value)


class CleanInvoice(BaseModel):
	model_config = ConfigDict(strict=True, extra="forbid", populate_by_name=True)

	invoice_id: Annotated[
		str,
		StringConstraints(strict=True, strip_whitespace=True, pattern=r"^INV-[0-9]+$"),
	]
	account_id: Annotated[
		str,
		StringConstraints(strict=True, strip_whitespace=True, pattern=r"^ACC-[0-9]+$"),
	]
	account_name: Annotated[
		str,
		StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=200),
	]
	contact_email: str | None = None
	region_code: RegionCode = Field(
		validation_alias=AliasChoices("region_code", "region"),
	)
	industry: Industry | None = None
	plan_code: PlanCode = Field(
		validation_alias=AliasChoices("plan_code", "plan"),
	)
	billing_cycle_code: BillingCycleCode = Field(
		validation_alias=AliasChoices("billing_cycle_code", "billing_cycle"),
	)
	seats: PositiveInt
	currency_code: CurrencyCode = Field(
		validation_alias=AliasChoices("currency_code", "currency"),
	)
	amount: Decimal
	discount_pct: DiscountPct
	status_code: StatusCode = Field(
		validation_alias=AliasChoices("status_code", "status"),
	)
	payment_method_code: PaymentMethodCode | None = Field(
		default=None,
		validation_alias=AliasChoices("payment_method_code", "payment_method"),
	)
	signup_date: date
	invoice_date: date
	churned: bool
	csat_score: Annotated[int, Field(strict=True, ge=1, le=5)] | None = None
	support_tickets: NonNegativeInt
	fx_rate: Decimal

	@model_validator(mode="before")
	@classmethod
	def normalize_fields(cls, value: Any) -> Any:
		if not isinstance(value, dict):
			return value
		data = dict(value)

		for key in ("invoice_id", "account_id", "account_name"):
			if key in data:
				data[key] = strip_whitespace_control(data[key])
		data["contact_email"] = normalize_email(data.get("contact_email"))

		if "region_code" in data or "region" in data:
			data["region_code"] = normalize_region(data.get("region_code", data.get("region")))
			data.pop("region", None)
		if "industry" in data:
			data["industry"] = normalize_industry(data.get("industry"))
		if "plan_code" in data or "plan" in data:
			data["plan_code"] = normalize_plan(data.get("plan_code", data.get("plan")))
			data.pop("plan", None)
		if "billing_cycle_code" in data or "billing_cycle" in data:
			data["billing_cycle_code"] = normalize_billing_cycle(
				data.get("billing_cycle_code", data.get("billing_cycle"))
			)
			data.pop("billing_cycle", None)
		if "currency_code" in data or "currency" in data:
			data["currency_code"] = normalize_currency(
				data.get("currency_code", data.get("currency"))
			)
			data.pop("currency", None)
		if "status_code" in data or "status" in data:
			data["status_code"] = normalize_status(data.get("status_code", data.get("status")))
			data.pop("status", None)
		if "payment_method_code" in data or "payment_method" in data:
			data["payment_method_code"] = normalize_payment_method(
				data.get("payment_method_code", data.get("payment_method"))
			)
			data.pop("payment_method", None)

		if "amount" in data:
			data["amount"] = parse_currency_amount(data["amount"])
		if "discount_pct" in data:
			data["discount_pct"] = parse_decimal(data["discount_pct"])
		if "fx_rate" in data:
			data["fx_rate"] = parse_decimal(data["fx_rate"])

		if "signup_date" in data:
			data["signup_date"] = parse_date(data["signup_date"])
		if "invoice_date" in data:
			data["invoice_date"] = parse_date(data["invoice_date"])
		if "churned" in data:
			data["churned"] = normalize_boolean(data["churned"])
		if "seats" in data:
			seats = strip_whitespace_control(data["seats"])
			data["seats"] = int(seats) if seats is not None and re.fullmatch(r"[0-9]+", seats) else data["seats"]
		if "support_tickets" in data:
			tickets = strip_whitespace_control(data["support_tickets"])
			data["support_tickets"] = int(tickets) if tickets is not None and re.fullmatch(r"[0-9]+", tickets) else data["support_tickets"]
		if "csat_score" in data and data["csat_score"] is not None:
			csat = strip_whitespace_control(data["csat_score"])
			data["csat_score"] = int(csat) if csat is not None and re.fullmatch(r"[0-9]+", csat) else data["csat_score"]
		return data

	@model_validator(mode="after")
	def validate_invoice(self) -> "CleanInvoice":
		if self.invoice_date < self.signup_date:
			raise ValueError("invoice_date must be on or after signup_date")
		if self.amount < 0 and self.status_code not in {
			StatusCode.VOID,
			StatusCode.CANCELLED,
			StatusCode.REFUNDED,
			StatusCode.CHARGED_BACK,
		}:
			raise ValueError("negative amount is allowed only for LOST status values")
		return self

	@computed_field
	@property
	def revenue_class(self) -> RevenueClass:
		if self.status_code == StatusCode.PAID:
			return RevenueClass.REALIZED
		if self.status_code in {StatusCode.PENDING, StatusCode.FAILED}:
			return RevenueClass.UNREALIZED
		return RevenueClass.LOST

	@computed_field
	@property
	def discounted_amount(self) -> Decimal:
		return self.amount * (Decimal("1") - self.discount_pct / Decimal("100"))

	@computed_field
	@property
	def amount_usd(self) -> Decimal:
		return (self.discounted_amount * self.fx_rate).quantize(
			Decimal("0.01"),
			rounding=ROUND_HALF_UP,
		)

	@computed_field
	@property
	def mrr_usd(self) -> Decimal:
		if self.billing_cycle_code == BillingCycleCode.ANNUAL:
			return (self.amount_usd / Decimal("12")).quantize(
				Decimal("0.01"),
				rounding=ROUND_HALF_UP,
			)
		return self.amount_usd


class QuarantineRecord(BaseModel):
	model_config = ConfigDict(strict=True, extra="forbid")

	source_table: NonEmptyString
	source_row_number: PositiveInt
	original_row: dict[str, Any]
	failure_reason: QuarantineFailureReason
	failure_detail: NonEmptyString
	ingested_at: datetime
	run_id: UUID

	@model_validator(mode="before")
	@classmethod
	def normalize_quarantine(cls, value: Any) -> Any:
		if not isinstance(value, dict):
			return value
		data = dict(value)
		if "source_table" in data:
			data["source_table"] = strip_whitespace_control(data["source_table"])
		if "source_row_number" in data:
			row_number = strip_whitespace_control(data["source_row_number"])
			data["source_row_number"] = int(row_number) if row_number is not None and row_number.isdigit() else data["source_row_number"]
		if "failure_reason" in data:
			reason = strip_whitespace_control(data["failure_reason"])
			data["failure_reason"] = (
				QuarantineFailureReason(reason.lower())
				if reason is not None
				else reason
			)
		if "failure_detail" in data:
			data["failure_detail"] = strip_whitespace_control(data["failure_detail"])
		if "run_id" in data and isinstance(data["run_id"], str):
			data["run_id"] = UUID(data["run_id"])
		return data


# Backward-compatible models for the existing employee/PTO pipeline.
class PTOType(str, Enum):
	VACATION = "Vacation"
	SICK = "Sick"
	PERSONAL = "Personal"
	PARENTAL = "Parental"
	BEREAVEMENT = "Bereavement"


class PTOStatus(str, Enum):
	APPROVED = "approved"
	PENDING = "pending"
	DENIED = "denied"


class EmployeeRecord(BaseModel):
	model_config = ConfigDict(strict=True, extra="forbid")

	id: PositiveInt
	first_name: NonEmptyString
	last_name: NonEmptyString
	email: str
	phone: str
	birthdate: date
	street_address: NonEmptyString
	city: NonEmptyString
	province: NonEmptyString
	postal_code: NonEmptyString


class PTORecord(BaseModel):
	model_config = ConfigDict(strict=True, extra="forbid")

	employee_id: PositiveInt
	pto_type: PTOType
	start_date: date
	end_date: date
	status: PTOStatus
	approver_id: PositiveInt

	@model_validator(mode="before")
	@classmethod
	def normalize_pto_fields(cls, value: Any) -> Any:
		if not isinstance(value, dict):
			return value
		data = dict(value)
		if "pto_type" in data:
			text = strip_whitespace_control(data["pto_type"])
			data["pto_type"] = (
				PTOType(text.title())
				if text is not None
				else text
			)
		if "status" in data:
			text = strip_whitespace_control(data["status"])
			data["status"] = (
				PTOStatus(text.lower())
				if text is not None
				else text
			)
		return data

	@model_validator(mode="after")
	def validate_pto_date_range(self) -> "PTORecord":
		if self.end_date < self.start_date:
			raise ValueError("end_date must be on or after start_date")
		return self


class QuarantinedRecord(BaseModel):
	"""Backward-compatible quarantine wrapper for the existing pipeline."""
	model_config = ConfigDict(strict=True, extra="forbid")

	original_row: dict[str, Any]
	failure_reason: NonEmptyString
