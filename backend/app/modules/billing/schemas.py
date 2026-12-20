"""Validated HTTP shapes for billing, receipts and lesson-credit operations."""
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Category = Literal["two_wheeler", "four_wheeler"]
PaymentMethod = Literal["cash", "card", "upi"]
TaxTreatment = Literal["taxable", "exempt", "zero_rated", "non_gst"]
InvoiceLineKind = Literal["school_fee", "government_fee", "other"]


class InvoiceCreate(BaseModel):
    payment_plan: Literal["full", "instalment"] = "full"
    category: Category | None = None
    student_id: int = Field(gt=0)
    course_id: int = Field(gt=0)
    enrolment_id: int | None = Field(default=None, gt=0)
    registration_id: int | None = Field(default=None, gt=0)
    discount_amount: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=2)
    additional_lessons: int = Field(default=0, ge=0, le=100)
    due_at: datetime | None = None
    credit_expires_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=500)
    school_tax_rate: Decimal = Field(default=Decimal("0.00"), ge=0, le=100, max_digits=5, decimal_places=2)
    school_tax_treatment: TaxTreatment | None = None
    additional_lines: list["InvoiceLineCreate"] = Field(default_factory=list, max_length=20)
    place_of_supply_state_code: str | None = Field(default=None, pattern=r"^\d{2}$")
    payer_name: str | None = Field(default=None, max_length=160)
    payer_gstin: str | None = Field(default=None, pattern=r"^\d{2}[A-Z0-9]{13}$")
    payer_id: int | None = Field(default=None, gt=0)
    source: str = Field(default="unspecified", min_length=2, max_length=80)

    @field_validator("due_at", "credit_expires_at")
    @classmethod
    def require_aware_datetimes(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("Datetime values must include a timezone offset.")
        return value

    @model_validator(mode="after")
    def validate_school_tax_treatment(self):
        if self.school_tax_treatment == "taxable" and self.school_tax_rate <= 0:
            raise ValueError("Taxable school fees require a positive configured GST rate.")
        if self.school_tax_treatment not in (None, "taxable") and self.school_tax_rate != 0:
            raise ValueError("Only taxable school fees may specify a GST rate.")
        if (self.payer_gstin and self.place_of_supply_state_code
                and self.payer_gstin[:2] != self.place_of_supply_state_code):
            raise ValueError("Payer GSTIN state code must match the place-of-supply state code.")
        return self


class PaymentCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: Literal["cash", "card", "upi"]
    idempotency_key: str = Field(min_length=8, max_length=128)
    reference: str | None = Field(default=None, max_length=160)


class RefundCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: Literal["cash", "card", "upi"]
    idempotency_key: str = Field(min_length=8, max_length=128)
    reference: str | None = Field(default=None, max_length=160)


class CreditAdjustment(BaseModel):
    student_id: int = Field(gt=0)
    category: Category
    credits: int = Field(ge=-100, le=100)
    idempotency_key: str = Field(min_length=8, max_length=128)
    expires_at: datetime | None = None
    reason: str = Field(min_length=3, max_length=500)

    @field_validator("expires_at")
    @classmethod
    def require_aware_expiry(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("Datetime values must include a timezone offset.")
        return value

    @field_validator("credits")
    @classmethod
    def require_nonzero_adjustment(cls, value: int) -> int:
        if value == 0:
            raise ValueError("Credit adjustment must be nonzero.")
        return value


class InvoiceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    invoice_number: str
    payment_plan: str = "full"
    credit_release: str = "proportional"
    plan_approved_by_id: int | None = None
    student_id: int
    course_id: int
    enrolment_id: int | None = None
    course_name: str
    category: Category
    subtotal: Decimal
    discount_amount: Decimal
    total_amount: Decimal
    tax_amount: Decimal = Decimal("0.00")
    supplier_name: str = "FirstGear Driving School"
    supplier_gstin: str | None = None
    supplier_state_code: str | None = None
    supplier_address: str | None = None
    place_of_supply_state_code: str | None = None
    payer_name: str | None = None
    payer_gstin: str | None = None
    payer_id: int | None = None
    source: str = "unspecified"
    total_lessons: int
    due_at: datetime | None
    credit_expires_at: datetime | None
    notes: str | None
    status: str
    created_at: datetime


class PaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    receipt_number: str
    invoice_id: int
    student_id: int
    amount: Decimal
    kind: str
    method: Literal["cash", "card", "upi"]
    reference: str | None
    paid_at: datetime


class InvoiceLineCreate(BaseModel):
    kind: InvoiceLineKind
    description: str = Field(min_length=2, max_length=240)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    tax_treatment: TaxTreatment = "non_gst"
    tax_rate: Decimal = Field(default=Decimal("0.00"), ge=0, le=100, max_digits=5, decimal_places=2)

    @field_validator("description")
    @classmethod
    def trim_description(cls, value: str) -> str:
        return value.strip()

    @field_validator("tax_rate")
    @classmethod
    def require_rate_for_taxable_line(cls, value: Decimal, info):
        if info.data.get("tax_treatment") == "taxable" and value <= 0:
            raise ValueError("Taxable lines require a positive configured GST rate.")
        if info.data.get("tax_treatment") != "taxable" and value != 0:
            raise ValueError("Only taxable lines may specify a GST rate.")
        return value


class InvoiceLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: InvoiceLineKind
    description: str
    quantity: Decimal
    unit_amount: Decimal
    tax_treatment: TaxTreatment
    tax_rate: Decimal
    base_amount: Decimal
    tax_amount: Decimal
    total_amount: Decimal


class BillingSettingsWrite(BaseModel):
    instalments_enabled: bool | None = None
    instalment_credit_release: Literal["proportional", "full"] | None = None
    extra_lesson_price: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    supplier_name: str = Field(min_length=2, max_length=160)
    supplier_gstin: str | None = Field(default=None, pattern=r"^\d{2}[A-Z0-9]{13}$")
    state_code: str | None = Field(default=None, pattern=r"^\d{2}$")
    address: str | None = Field(default=None, max_length=500)

    @field_validator("supplier_name", "address", mode="before")
    @classmethod
    def trim_settings_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_gstin_state(self):
        if self.supplier_gstin and self.state_code and self.supplier_gstin[:2] != self.state_code:
            raise ValueError("Supplier GSTIN state code must match the configured school state code.")
        return self


class InvoiceAdjustmentCreate(BaseModel):
    amount_delta: Decimal = Field(max_digits=12, decimal_places=2)
    reason: str = Field(min_length=3, max_length=500)
    idempotency_key: str = Field(min_length=8, max_length=128)

    @field_validator("amount_delta")
    @classmethod
    def require_nonzero(cls, value: Decimal) -> Decimal:
        if value == 0:
            raise ValueError("Adjustment amount must be nonzero.")
        return value

    @field_validator("reason", mode="before")
    @classmethod
    def trim_reason(cls, value):
        return value.strip() if isinstance(value, str) else value
