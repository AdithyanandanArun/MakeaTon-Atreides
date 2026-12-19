"""Validation and response contracts for expense records."""

from datetime import datetime
from decimal import Decimal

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
