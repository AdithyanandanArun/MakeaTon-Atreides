"""Persist in-app notifications, deduplication keys and optional external delivery logs."""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.modules.enquiries import models as enquiry_models  # noqa: F401 - register callback FK


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _uuid() -> str:
    return str(uuid4())


class Notification(Base):
    """Store in-app notifications and reminders with idempotent deduplication keys."""

    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    recipient_user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSON, nullable=False, default=dict)
    dedupe_key: Mapped[str | None] = mapped_column(String(160), nullable=True, unique=True)
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    deliveries: Mapped[list[NotificationDelivery]] = relationship(
        back_populates="notification", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(
            "event_type IN ("
            "'registration', 'document_review', 'resource_assignment', "
            "'lesson_booking', 'lesson_cancellation', 'instructor_reassignment', "
            "'test_appointment', 'payment_reminder', 'fleet_alert', 'callback', 'lesson_reminder', 'lesson_rescheduled')",
            name="notification_event_type_valid",
        ),
        Index("ix_notifications_recipient_read_created", "recipient_user_id", "is_read", "created_at"),
        Index("ix_notifications_event_type", "event_type"),
    )


class NotificationDelivery(Base):
    """Record delivery attempts for optional external adapters (email, SMS, WhatsApp)."""

    __tablename__ = "notification_deliveries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    notification_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("notifications.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(20), nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="skipped")
    detail: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    attempts: Mapped[int] = mapped_column(default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    history: Mapped[list] = mapped_column(JSON, default=list)

    notification: Mapped[Notification] = relationship(back_populates="deliveries")

    __table_args__ = (
        UniqueConstraint("notification_id", "channel", name="uq_notification_delivery_channel"),
        CheckConstraint(
            "channel IN ('email', 'sms', 'whatsapp')",
            name="notification_delivery_channel_valid",
        ),
        CheckConstraint(
            "status IN ('pending', 'sent', 'skipped', 'failed')",
            name="notification_delivery_status_valid",
        ),
        Index("ix_notification_deliveries_notification", "notification_id"),
    )


class Preference(Base):
    __tablename__ = "communication_preferences"

    user_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"), primary_key=True)
    lesson_reminders: Mapped[bool] = mapped_column(default=True)
    whatsapp: Mapped[bool] = mapped_column(default=False)


class Call(Base):
    """A human callback queue. Creating a row never initiates a public phone call."""
    __tablename__ = "communication_calls"
    __table_args__ = (
        Index("ix_calls_status_due", "status", "scheduled_at"),
        Index("uq_calls_creator_key", "created_by", "idempotency_key", unique=True),
        CheckConstraint("status IN ('scheduled','completed','failed','cancelled')", name="call_status"),
        CheckConstraint("(student_id IS NULL) <> (enquiry_id IS NULL)", name="call_target"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id"), index=True)
    enquiry_id: Mapped[int | None] = mapped_column(ForeignKey("enquiries.id"), index=True)
    booking_id: Mapped[int | None] = mapped_column(ForeignKey("bookings.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"))
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    request_hash: Mapped[str | None] = mapped_column(String(64))
    purpose: Mapped[str] = mapped_column(String(25))
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), default="scheduled")
    outcome: Mapped[str | None] = mapped_column(String(500))
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EventReceipt(Base):
    __tablename__ = "communication_event_receipts"
    event_id: Mapped[int] = mapped_column(ForeignKey("scheduling_events.id"), primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
