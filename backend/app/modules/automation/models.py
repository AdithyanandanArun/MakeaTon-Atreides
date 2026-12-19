"""Automation persistence. Scheduling owns the booking; these rows only track consent and confirmation."""
from datetime import UTC, datetime

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _now() -> datetime:
    return datetime.now(UTC)


class AutoSetting(Base):
    """Per-student policy: staff set the deadline and routing, the student opts in."""

    __tablename__ = "automation_settings"
    __table_args__ = (
        CheckConstraint("state IN ('armed', 'booked', 'expired', 'closed')", name="valid_state"),
        CheckConstraint("category IN ('two_wheeler', 'four_wheeler')", name="valid_category"),
    )

    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), primary_key=True)
    category: Mapped[str] = mapped_column(String(20))
    route_id: Mapped[int] = mapped_column(ForeignKey("routes.id"))
    pickup: Mapped[str | None] = mapped_column(String(240))
    dropoff: Mapped[str | None] = mapped_column(String(240))
    instructor_id: Mapped[int | None] = mapped_column(ForeignKey("instructors.id"))
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    opted_in: Mapped[bool] = mapped_column(Boolean, default=False)
    call_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    state: Mapped[str] = mapped_column(String(10), default="armed")
    set_by: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class AutoBooking(Base):
    """Provisional/confirmed state of one automatically reserved lesson."""

    __tablename__ = "automation_bookings"
    __table_args__ = (
        CheckConstraint("status IN ('provisional', 'confirmed', 'expired', 'cancelled')", name="valid_status"),
        # Reserve once: at most one unresolved reservation per student.
        Index("uq_automation_one_provisional", "student_id", unique=True,
              postgresql_where=text("status = 'provisional'"), sqlite_where=text("status = 'provisional'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"))
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id"), unique=True)
    status: Mapped[str] = mapped_column(String(12), default="provisional")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    needs_followup: Mapped[bool] = mapped_column(Boolean, default=False)
    followup_note: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AutoCall(Base):
    """Scheduled confirmation call with retry bookkeeping."""

    __tablename__ = "automation_calls"
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'placed', 'done', 'fallback', 'cancelled')", name="valid_status"),
        Index("ix_automation_calls_due", "status", "next_attempt_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    auto_booking_id: Mapped[int] = mapped_column(ForeignKey("automation_bookings.id"), unique=True)
    status: Mapped[str] = mapped_column(String(10), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    provider_ref: Mapped[str | None] = mapped_column(String(128))
    last_error: Mapped[str | None] = mapped_column(String(255))


class AutoOutcome(Base):
    """Idempotency record for provider outcome events."""

    __tablename__ = "automation_outcomes"

    event_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    call_id: Mapped[int] = mapped_column(ForeignKey("automation_calls.id"))
    request_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
