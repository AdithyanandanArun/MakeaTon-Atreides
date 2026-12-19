"""Validation and response contracts for expense records."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator


class ExpenseCreate(BaseModel):
    category: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=3, max_length=500)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    incurred_at: AwareDatetime

    @field_validator("category", "description", mode="before")
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class ExpenseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category: str
    description: str
    amount: Decimal
    incurred_at: datetime
    created_by_id: int
    created_at: datetime


class InstructorRateCreate(BaseModel):
    instructor_id: int = Field(gt=0)
    hourly_rate: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    effective_from: AwareDatetime


class InstructorRateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    instructor_id: int
    hourly_rate: Decimal
    effective_from: datetime
    effective_to: datetime | None
    created_by_id: int
    created_at: datetime


class TeachingRecordCreate(BaseModel):
    booking_id: int = Field(gt=0)
    actual_minutes: int = Field(gt=0, le=600)
    idempotency_key: str = Field(min_length=8, max_length=128)


class PayrollRunCreate(BaseModel):
    start_at: AwareDatetime
    end_at: AwareDatetime
    idempotency_key: str = Field(min_length=8, max_length=128)


class PayrollAdjustmentCreate(BaseModel):
    instructor_id: int | None = Field(default=None, gt=0)
    amount_delta: Decimal = Field(max_digits=12, decimal_places=2)
    reason: str = Field(min_length=3, max_length=500)
    idempotency_key: str = Field(min_length=8, max_length=128)

    @field_validator("reason", mode="before")
    @classmethod
    def trim_reason(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("amount_delta")
    @classmethod
    def require_nonzero_adjustment(cls, value: Decimal) -> Decimal:
        if value == 0:
            raise ValueError("Payroll adjustment must be nonzero.")
        return value


class PayrollPaymentCreate(BaseModel):
    instructor_id: int = Field(gt=0)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    method: Literal["cash", "card", "upi", "bank_transfer"]
    reference: str | None = Field(default=None, max_length=160)
    idempotency_key: str = Field(min_length=8, max_length=128)
