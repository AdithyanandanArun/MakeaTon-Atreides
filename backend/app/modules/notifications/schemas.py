"""Define validated HTTP request and response shapes for notifications and reminders."""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class NotificationEventType(StrEnum):
    REGISTRATION = "registration"
    DOCUMENT_REVIEW = "document_review"
    RESOURCE_ASSIGNMENT = "resource_assignment"
    LESSON_BOOKING = "lesson_booking"
    LESSON_CANCELLATION = "lesson_cancellation"
    INSTRUCTOR_REASSIGNMENT = "instructor_reassignment"
    TEST_APPOINTMENT = "test_appointment"
    PAYMENT_REMINDER = "payment_reminder"
    FLEET_ALERT = "fleet_alert"
    CALLBACK = "callback"
    LESSON_REMINDER = "lesson_reminder"
    LESSON_RESCHEDULED = "lesson_rescheduled"


class ExternalChannel(StrEnum):
    EMAIL = "email"
    SMS = "sms"
    WHATSAPP = "whatsapp"


class NotificationDeliveryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    channel: ExternalChannel
    provider: str
    status: str
    detail: str | None = None
    attempted_at: datetime


class NotificationCreate(BaseModel):
    """Coordinated event payload contract usable by licensing, operations, billing and learning."""

    recipient_user_id: str = Field(min_length=1, max_length=64)
    event_type: NotificationEventType
    title: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=2, max_length=3000)
    payload: dict[str, object] = Field(default_factory=dict)
    dedupe_key: str | None = Field(default=None, min_length=2, max_length=160)
    channels: list[ExternalChannel] = Field(default_factory=list, max_length=3)


class NotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    recipient_user_id: str
    event_type: NotificationEventType
    title: str
    body: str
    payload: dict[str, object]
    dedupe_key: str | None = None
    is_read: bool
    read_at: datetime | None = None
    created_by: str | None = None
    created_at: datetime
    deliveries: list[NotificationDeliveryRead] = Field(default_factory=list)


class NotificationEmitResponse(BaseModel):
    notification: NotificationRead
    deduplicated: bool


class UnreadCountRead(BaseModel):
    unread_count: int


class AdapterStatusRead(BaseModel):
    channel: str
    provider: str
    enabled: bool
