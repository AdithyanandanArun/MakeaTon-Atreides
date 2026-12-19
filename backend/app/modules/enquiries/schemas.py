"""Validated request and response contracts for enquiry management."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EnquirySource = Literal["walk_in", "phone", "website", "referral", "social_media", "other", "whatsapp", "parent"]
EnquiryStatus = Literal["open", "closed", "converted"]
ConversionKind = Literal["trial", "enrolment"]
VehiclePreference = Literal["two_wheeler", "four_wheeler", "both", "undecided"]
LicenceStatus = Literal["none", "learner", "driving", "unknown"]


def require_aware_datetime(value: datetime | None) -> datetime | None:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise ValueError("Datetime values must include a timezone.")
    return value


def clean_name(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Name cannot be blank.")
    return value


def validate_phone(value: str) -> str:
    value = value.strip()
    if sum(character.isdecimal() for character in value) < 5:
        raise ValueError("Enter a phone number with at least five digits.")
    return value


class EnquiryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    phone: str = Field(min_length=5, max_length=32)
    email: str | None = Field(default=None, max_length=320)
    source: EnquirySource
    source_detail: str | None = Field(default=None, max_length=160)
    vehicle_preference: VehiclePreference | None = None
    licence_status: LicenceStatus | None = None
    timing_preference: str | None = Field(default=None, max_length=160)
    pickup_preference: str | None = Field(default=None, max_length=240)
    assigned_to_id: int | None = Field(default=None, gt=0)
    notes: str | None = Field(default=None, max_length=4000)
    follow_up_at: datetime | None = None

    @field_validator("name")
    @classmethod
    def name_is_not_blank(cls, value: str) -> str:
        return clean_name(value)

    @field_validator("phone")
    @classmethod
    def phone_has_enough_digits(cls, value: str) -> str:
        return validate_phone(value)

    @field_validator("follow_up_at")
    @classmethod
    def follow_up_is_timezone_aware(cls, value: datetime | None) -> datetime | None:
        return require_aware_datetime(value)

    @field_validator("email")
    @classmethod
    def email_is_valid(cls, value: str | None) -> str | None:
        if value is None:
            return value
        local, separator, domain = value.strip().partition("@")
        if not separator or not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
            raise ValueError("Enter a valid email address.")
        return value.strip()


class EnquiryUpdate(BaseModel):
    name: str = Field(default=None, min_length=1, max_length=160)
    phone: str = Field(default=None, min_length=5, max_length=32)
    email: str | None = Field(default=None, max_length=320)
    source: EnquirySource = Field(default=None)
    source_detail: str | None = Field(default=None, max_length=160)
    vehicle_preference: VehiclePreference | None = None
    licence_status: LicenceStatus | None = None
    timing_preference: str | None = Field(default=None, max_length=160)
    pickup_preference: str | None = Field(default=None, max_length=240)
    assigned_to_id: int | None = Field(default=None, gt=0)
    notes: str | None = Field(default=None, max_length=4000)
    follow_up_at: datetime | None = None
    status: Literal["open", "closed"] = Field(default=None)
    closed_reason: str | None = Field(default=None, max_length=500)

    @field_validator("name")
    @classmethod
    def name_is_not_blank(cls, value: str) -> str:
        return clean_name(value)

    @field_validator("phone")
    @classmethod
    def phone_has_enough_digits(cls, value: str) -> str:
        return validate_phone(value)

    @field_validator("follow_up_at")
    @classmethod
    def follow_up_is_timezone_aware(cls, value: datetime | None) -> datetime | None:
        return require_aware_datetime(value)

    @field_validator("email")
    @classmethod
    def email_is_valid(cls, value: str | None) -> str | None:
        if value is None:
            return value
        local, separator, domain = value.strip().partition("@")
        if not separator or not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
            raise ValueError("Enter a valid email address.")
        return value.strip()


class EnquiryConvert(BaseModel):
    """Convert a lead. Pick an existing learner explicitly when several profiles share the phone."""

    kind: ConversionKind
    student_id: int | None = Field(default=None, gt=0)
    create_new: bool = False

    @model_validator(mode="after")
    def one_profile_choice(self):
        if self.student_id is not None and self.create_new:
            raise ValueError("Reuse an existing learner or create a new profile, not both.")
        return self


class EnquiryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    phone: str
    email: str | None
    source: EnquirySource
    source_detail: str | None
    vehicle_preference: VehiclePreference | None
    licence_status: LicenceStatus | None
    timing_preference: str | None
    pickup_preference: str | None
    notes: str | None
    follow_up_at: datetime | None
    status: EnquiryStatus
    closed_reason: str | None
    closed_at: datetime | None
    assigned_to_id: int | None
    created_by_id: int | None
    converted_student_id: int | None
    converted_kind: ConversionKind | None
    converted_at: datetime | None
    trial_converted_at: datetime | None
    created_at: datetime
    updated_at: datetime


class SourceConversionReport(BaseModel):
    source: EnquirySource
    total: int
    converted: int
    conversion_rate: float


class ConversionReport(BaseModel):
    total: int
    converted: int
    conversion_rate: float
    by_source: list[SourceConversionReport]


class RateMetric(BaseModel):
    """A ratio with its counts, so the UI can show 'n of d' and an empty cohort is explicit."""

    numerator: int
    denominator: int
    rate: float | None


class ConversionFunnel(BaseModel):
    since: datetime | None
    until: datetime | None
    enquiry_to_enrolment: RateMetric
    trial_to_enrolment: RateMetric
    definitions: dict[str, str]


ContactChannel = Literal["call", "whatsapp", "sms", "email", "walk_in", "other"]
ContactDirection = Literal["inbound", "outbound"]
ContactOutcome = Literal["spoke", "no_answer", "left_message", "callback_requested", "sent", "received", "other"]
EventKind = Literal["created", "contact", "import", "updated", "closed", "reopened", "converted"]
ImportProvider = Literal["website_form", "whatsapp", "meta_lead_ads", "generic"]


class ContactLog(BaseModel):
    """A conversation staff had with a lead outside the system (call, WhatsApp, SMS, e-mail, in person)."""

    channel: ContactChannel
    direction: ContactDirection
    outcome: ContactOutcome | None = None
    summary: str = Field(min_length=1, max_length=2000)
    occurred_at: datetime | None = None
    follow_up_at: datetime | None = None

    @field_validator("summary")
    @classmethod
    def summary_is_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Describe what was discussed.")
        return value

    @field_validator("occurred_at", "follow_up_at")
    @classmethod
    def timezone_aware(cls, value: datetime | None) -> datetime | None:
        return require_aware_datetime(value)


class EnquiryEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    enquiry_id: int
    kind: EventKind
    channel: ContactChannel | None
    direction: ContactDirection | None
    outcome: str | None
    summary: str | None
    provider: str | None
    external_id: str | None
    actor_id: int | None
    actor_name: str | None = None
    details: dict | None
    occurred_at: datetime
    created_at: datetime


class ImportRequest(BaseModel):
    provider: ImportProvider
    records: list[dict] = Field(min_length=1, max_length=200)


class ImportRowResult(BaseModel):
    index: int
    status: Literal["created", "duplicate_reference", "duplicate_contact", "rejected"]
    enquiry_id: int | None = None
    message: str | None = None
    warnings: list[str] = []


class ImportResult(BaseModel):
    provider: ImportProvider
    created: int
    duplicates: int
    rejected: int
    rows: list[ImportRowResult]


class ProviderRead(BaseModel):
    key: ImportProvider
    label: str
    source: EnquirySource
