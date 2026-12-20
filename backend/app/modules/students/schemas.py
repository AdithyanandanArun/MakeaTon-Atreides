"""Validate student profile, application and staff decision payloads."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.modules.identity.schemas import Email, InvitationIssued
from app.modules.students.models import Category
from app.modules.students.phone import MAX_DIGITS, MIN_DIGITS, digits_only


class ProfileInput(BaseModel):
    phone: Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9]{8,15}$")]


class ApplicationInput(BaseModel):
    categories: Annotated[set[Category], Field(min_length=1, max_length=2)]
    path: Literal["trial", "direct"]


class ReviewInput(BaseModel):
    status: Literal["approved", "rejected"]
    course_id: int | None = Field(default=None, gt=0)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None

    @model_validator(mode="after")
    def validate_decision(self):
        if self.status == "approved" and self.course_id is None:
            raise ValueError("Select a course before approving.")
        if self.status == "rejected" and self.reason is None:
            raise ValueError("Provide a rejection reason.")
        return self


class ProfileView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    account_id: UUID | None
    phone: str
    created_at: datetime


class EventView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    status: str
    reason: str | None
    occurred_at: datetime


class RegistrationSummary(BaseModel):
    id: int
    category: str
    status: str
    course_id: int | None
    pending_requirements: list[str]


class RegistrationView(BaseModel):
    id: int
    category: Category
    status: str
    course_id: int | None
    requested_course_id: int | None = None
    requested_course_name: str | None = None
    requested_extra_lessons: int = 0
    trial_booking_id: int | None
    pending_requirements: list[str]
    history: list[EventView]


class StudentRecord(ProfileView):
    display_name: str
    registrations: list[RegistrationView]


class CourseAssignment(BaseModel):
    category: Category
    course_id: int = Field(gt=0)


class AdmissionInput(BaseModel):
    """One staff-side admission: walk-in, parent-assisted, trial or returning learner."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    phone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=MIN_DIGITS, max_length=24)]
    email: Email | None = None
    path: Literal["direct", "trial"] = "direct"
    categories: Annotated[set[Category], Field(min_length=1, max_length=2)]
    courses: list[CourseAssignment] = Field(default_factory=list, max_length=2)
    enquiry_id: int | None = Field(default=None, gt=0)
    student_id: int | None = Field(default=None, gt=0)
    allow_duplicate_phone: bool = False

    @model_validator(mode="after")
    def validate_admission(self):
        if not MIN_DIGITS <= len(digits_only(self.phone)) <= MAX_DIGITS:
            raise ValueError("Enter a phone number with 8 to 15 digits.")
        if self.courses:
            assigned = [course.category for course in self.courses]
            if len(set(assigned)) != len(assigned) or not set(assigned) <= self.categories:
                raise ValueError("Assign at most one course to each selected category.")
            if self.path == "trial":
                raise ValueError("Trials are converted to a course later; remove the course assignments.")
        if self.student_id is not None and self.allow_duplicate_phone:
            raise ValueError("Reuse an existing learner or create a separate profile, not both.")
        return self


class AdmissionResult(BaseModel):
    student: StudentRecord
    created_profile: bool


class LearnerMatch(BaseModel):
    id: int
    display_name: str
    phone: str
    email: str | None
    has_account: bool
    registrations: list[str]


class EnquiryMatch(BaseModel):
    id: int
    name: str
    phone: str
    email: str | None
    status: str
    source: str


class LookupResult(BaseModel):
    learners: list[LearnerMatch]
    enquiries: list[EnquiryMatch]


RelationKind = Literal["mother", "father", "guardian", "other"]
ConsentNote = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=500)]


class GuardianLinkInput(BaseModel):
    """A learner authorizes an existing guardian account by its email address."""

    parent_email: Email
    relation: RelationKind


class StaffGuardianLinkInput(GuardianLinkInput):
    consent_note: ConsentNote


class GuardianInvitationInput(BaseModel):
    """Staff record a guardian the learner authorized in person and invite them to activate."""

    model_config = ConfigDict(extra="forbid")

    display_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    phone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=MIN_DIGITS, max_length=24)] | None = None
    email: Email | None = None
    relation: RelationKind
    consent_note: ConsentNote

    @model_validator(mode="after")
    def validate_phone(self):
        if self.phone is not None and not MIN_DIGITS <= len(digits_only(self.phone)) <= MAX_DIGITS:
            raise ValueError("Enter a phone number with 8 to 15 digits.")
        return self


class ActivationInvitationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email | None = None


class GuardianLinkView(BaseModel):
    id: int
    student_id: int
    parent_name: str
    parent_email: str | None
    relation: RelationKind
    status: Literal["active", "revoked"]
    authorized_by: Literal["student", "staff"]
    consent_note: str | None
    activated: bool
    created_at: datetime
    revoked_at: datetime | None


class GuardianInvitationResult(BaseModel):
    link: GuardianLinkView
    invitation: InvitationIssued


class SignatureInput(BaseModel):
    form_version: Annotated[str, StringConstraints(min_length=1, max_length=32)]
    signer_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    signer_relation: Literal["self", "parent", "guardian"] | None = None
    signature_data_url: Annotated[str, StringConstraints(max_length=400_000)]


class SignatureView(BaseModel):
    id: int
    student_id: int
    form_version: str
    form_sha256: str
    signer_name: str
    signer_relation: Literal["self", "parent", "guardian"]
    recorded_by_name: str
    signed_at: datetime


class EnrolmentFormView(BaseModel):
    version: str
    title: str
    body: str
    sha256: str
