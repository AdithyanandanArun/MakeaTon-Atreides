"""Validated HTTP shapes for billing, receipts and lesson-credit operations."""
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Category = Literal["two_wheeler", "four_wheeler"]
PaymentMethod = Literal["cash", "upi"]


class InvoiceCreate(BaseModel):
    category: Category | None = None
    student_id: int = Field(gt=0)
    course_id: int = Field(gt=0)
    discount_amount: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=12, decimal_places=2)
    additional_lessons: int = Field(default=0, ge=0, le=100)
    due_at: datetime | None = None
    credit_expires_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("due_at", "credit_expires_at")
    @classmethod
    def require_aware_datetimes(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("Datetime values must include a timezone offset.")
        return value


class PaymentCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: PaymentMethod
    idempotency_key: str = Field(min_length=8, max_length=128)
    reference: str | None = Field(default=None, max_length=160)


class RefundCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: PaymentMethod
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
    student_id: int
    course_id: int
    course_name: str
    category: Category
    subtotal: Decimal
    discount_amount: Decimal
    total_amount: Decimal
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
    method: PaymentMethod
    reference: str | None
    paid_at: datetime
