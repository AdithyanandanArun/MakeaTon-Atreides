"""Validated request and response contracts for enquiry management."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

EnquirySource = Literal["walk_in", "phone", "website", "referral", "social_media", "other"]
EnquiryStatus = Literal["open", "closed", "converted"]
ConversionKind = Literal["trial", "enrolment"]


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
    notes: str | None = Field(default=None, max_length=4000)
    follow_up_at: datetime | None = None
    status: Literal["open", "closed"] = Field(default=None)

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
    kind: ConversionKind


class EnquiryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    phone: str
    email: str | None
    source: EnquirySource
    source_detail: str | None
    notes: str | None
    follow_up_at: datetime | None
    status: EnquiryStatus
    created_by_id: int | None
    converted_student_id: int | None
    converted_kind: ConversionKind | None
    converted_at: datetime | None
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
