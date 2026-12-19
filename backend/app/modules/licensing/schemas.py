"""Validate licence applications, test attempts and recorded licences."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.modules.licensing.models import LicenceKind
from app.modules.students.models import Category

Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class PrepareApplication(BaseModel):
    kind: LicenceKind
    category: Category


class Submission(BaseModel):
    external_reference: Reference


class Appointment(BaseModel):
    starts_at: AwareDatetime
    location: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
    booking_id: int | None = Field(default=None, gt=0)


class Result(BaseModel):
    attempt_number: int = Field(gt=0)
    outcome: Literal["passed", "failed"]
    failure_reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None

    @model_validator(mode="after")
    def validate_failure(self):
        if self.outcome == "failed" and self.failure_reason is None:
            raise ValueError("Record a failure reason.")
        return self


class VerifyLicence(BaseModel):
    document_id: UUID
    number: Reference
    valid_from: date
    valid_until: date

    @model_validator(mode="after")
    def validate_dates(self):
        if self.valid_until <= self.valid_from:
            raise ValueError("The licence expiry date must follow the start date.")
        return self


class AttemptView(Appointment):
    model_config = ConfigDict(from_attributes=True)
    number: int
    vehicle_id: int | None
    instructor_id: int | None
    outcome: str | None
    failure_reason: str | None


class ApplicationView(BaseModel):
    id: int
    student_id: int
    category: Category
    kind: LicenceKind
    status: str
    external_reference: str | None
    created_at: datetime
    attempts: list[AttemptView]
    licence: VerifyLicence | None
    pending_requirements: list[str]


class Eligibility(BaseModel):
    eligible: bool
    reason: str | None = None
