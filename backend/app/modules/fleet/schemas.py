"""Typed fleet desk requests. All amounts in INR."""

from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Money = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]
Cost = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
Details = Annotated[str, Field(min_length=1, max_length=450)]
Reference = Annotated[str, Field(min_length=1, max_length=200)]
PositiveId = Annotated[int, Field(gt=0)]
Reading = Annotated[int, Field(ge=0, le=2147483647)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class VehicleRequest(Request):
    vehicle_id: PositiveId


class DocumentRequest(VehicleRequest):
    kind: str = Field(min_length=1, max_length=80)
    reference: Reference
    expires: date
    required: bool = True


class Resolution(Request):
    details: Details


class IncidentRequest(VehicleRequest):
    details: Details
    severity: Literal["minor", "major", "critical"] = "major"


class Reassignment(VehicleRequest):
    booking_id: PositiveId


class ExpenseRequest(VehicleRequest):
    category: Literal["fuel", "maintenance", "repair", "insurance", "other"]
    amount: Money
    details: Details
    reference: Reference | None = None
    incurred_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))
    litres: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=3)
    unit_price: Money | None = None
    odometer: Reading | None = None
    incident_id: PositiveId | None = None
    next_due: date | None = None
    parts: Cost | None = None
    labour: Cost | None = None

    @model_validator(mode="after")
    def reconcile(self):
        if self.category == "fuel":
            if self.litres is None or self.unit_price is None or self.odometer is None:
                raise ValueError("Fuel requires litres, unit price and odometer.")
            if (self.litres * self.unit_price).quantize(
                Decimal("0.01"), ROUND_HALF_UP
            ) != self.amount:
                raise ValueError("Fuel amount must equal litres times unit price.")
        elif self.litres is not None or self.unit_price is not None:
            raise ValueError("Only fuel uses litres and unit price.")
        if (self.parts or 0) + (self.labour or 0) > self.amount:
            raise ValueError("Parts and labour exceed the total.")
        return self


class FineRequest(VehicleRequest):
    violation_at: AwareDatetime
    details: Details
    amount: Money
    reference: Reference


class FineResolution(Resolution):
    driver: Reference
    paid: bool = False
    reference: Reference | None = None


class UsageRequest(VehicleRequest):
    booking_id: PositiveId | None = None
    driver: Reference
    start_at: AwareDatetime
    end_at: AwareDatetime
    start_km: Reading | None = None
    end_km: Reading | None = None

    @model_validator(mode="after")
    def interval(self):
        if self.start_at >= self.end_at or self.end_at > datetime.now(UTC):
            raise ValueError("Enter an actual completed driving interval.")
        if (self.start_km is None) != (self.end_km is None) or (
            self.end_km is not None and self.end_km < self.start_km
        ):
            raise ValueError("Enter both readings in increasing order.")
        return self


class RequirementRequest(Request):
    category: Literal["two_wheeler", "four_wheeler"]
    kind: str = Field(min_length=1, max_length=80)
    required: bool


class CorrectionRequest(Request):
    details: Details
    amount: Money
    reason: Details
    litres: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=3)
    unit_price: Money | None = None
