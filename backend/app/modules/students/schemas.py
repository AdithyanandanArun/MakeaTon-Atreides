"""Validate student profile, application and staff decision payloads."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.modules.students.models import Category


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


class RegistrationView(BaseModel):
    id: int
    category: Category
    status: str
    course_id: int | None
    trial_booking_id: int | None
    pending_requirements: list[str]
    history: list[EventView]


class StudentRecord(ProfileView):
    display_name: str
    registrations: list[RegistrationView]
