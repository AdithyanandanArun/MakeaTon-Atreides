"""Persist synced lifecycle snapshots from registration, documents, licensing, scheduling and billing."""
from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Index, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class StudentLifecycleSnapshot(Base):
    """Read-model bridge aggregating student lifecycle, booking and billing state for dashboards."""

    __tablename__ = "student_lifecycle_snapshots"

    student_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    student_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    vehicle_category: Mapped[str] = mapped_column(String(32), nullable=False, default="four_wheeler")

    registration_status: Mapped[str] = mapped_column(String(32), nullable=False, default="new")
    documents_status: Mapped[str] = mapped_column(String(32), nullable=False, default="missing")
    pending_documents: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)

    learners_licence_status: Mapped[str] = mapped_column(String(32), nullable=False, default="not_started")
    learners_licence_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    learners_licence_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    learners_licence_appointment_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    practical_lessons_completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    practical_lessons_required: Mapped[int] = mapped_column(Integer, nullable=False, default=15)

    driving_test_status: Mapped[str] = mapped_column(String(32), nullable=False, default="not_started")
    driving_test_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    driving_test_appointment_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    driving_test_last_result: Mapped[str | None] = mapped_column(String(24), nullable=True)

    licence_issued: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    licence_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    licence_issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    assigned_instructor_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    assigned_instructor_name: Mapped[str | None] = mapped_column(String(150), nullable=True)

    next_booking: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    credits_summary: Mapped[dict[str, object] | None] = mapped_column(JSON, nullable=True)
    upcoming_appointments: Mapped[list[dict[str, object]]] = mapped_column(JSON, nullable=False, default=list)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler', 'both')",
            name="lifecycle_vehicle_category_valid",
        ),
        CheckConstraint(
            "registration_status IN ('new', 'pending_approval', 'enrolled', 'rejected')",
            name="lifecycle_registration_status_valid",
        ),
        CheckConstraint(
            "documents_status IN ('missing', 'pending_review', 'rejected', 'verified')",
            name="lifecycle_documents_status_valid",
        ),
        CheckConstraint(
            "learners_licence_status IN ('not_started', 'applied', 'appointment_booked', 'failed', 'verified')",
            name="lifecycle_ll_status_valid",
        ),
        CheckConstraint(
            "driving_test_status IN ('not_started', 'preparing', 'applied', 'scheduled', 'failed', 'passed')",
            name="lifecycle_dt_status_valid",
        ),
        Index("ix_lifecycle_assigned_instructor", "assigned_instructor_id"),
    )
