"""Validate licence applications, test attempts and recorded licences."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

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


class ExistingLicence(VerifyLicence, PrepareApplication):
    pass


class CancelAppointment(BaseModel):
    attempt_number: int = Field(gt=0)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class LicenceReviewInput(BaseModel):
    rating: int = Field(ge=1, le=5)
    feedback: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)] | None = None


class LicenceReviewView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rating: int
    feedback: str | None
    submitted_at: datetime


class NextCourseOffer(BaseModel):
    course_id: int
    name: str
    category: Category
    price: Decimal
    reason: str


class AttemptView(Appointment):
    @field_validator("starts_at", mode="before")
    @classmethod
    def normalize_sqlite_time(cls, value):
        return value.replace(tzinfo=UTC) if isinstance(value, datetime) and not value.tzinfo else value


    model_config = ConfigDict(from_attributes=True)
    number: int
    vehicle_id: int | None
    instructor_id: int | None
    outcome: str | None
    failure_reason: str | None


class CalendarEntry(AttemptView):
    student_id: int
    student_name: str
    application_id: int
    kind: LicenceKind
    category: Category


class ApplicationView(BaseModel):
    responsible_id: UUID | None
    test_eligible_from: date | None = None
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
    review: LicenceReviewView | None = None
    next_course_offer: NextCourseOffer | None = None
    practice_prompt: str | None = None
    retest_prompt: str | None = None


class Eligibility(BaseModel):
    eligible: bool
    reason: str | None = None
