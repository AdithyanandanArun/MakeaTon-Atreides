"""Store reusable student profiles, registration requests and review history."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, LargeBinary, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.db.base import Base


class Category(StrEnum):
    TWO_WHEELER = "two_wheeler"
    FOUR_WHEELER = "four_wheeler"


class Student(Base):
    __tablename__ = "students"

    id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"), primary_key=True)
    enrolled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trial_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    test_result: Mapped[str | None]
    test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    account_id: Mapped[UUID | None] = mapped_column(ForeignKey("accounts.id"), unique=True)
    phone: Mapped[str] = mapped_column(String(18))
    setup: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Registration(Base):
    __tablename__ = "registrations"
    __table_args__ = (
        UniqueConstraint("student_id", "category"),
        CheckConstraint("category IN ('two_wheeler', 'four_wheeler')", name="vehicle_category"),
        CheckConstraint(
            "status IN ('trial_requested', 'submitted', 'approved', 'rejected')",
            name="status",
        ),
        CheckConstraint("requested_extra_lessons BETWEEN 0 AND 100", name="requested_extra_lessons"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    category: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))
    course_id: Mapped[int | None]
    requested_course_id: Mapped[int | None] = mapped_column(ForeignKey("courses.id"))
    requested_extra_lessons: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    enquiry_id: Mapped[int | None] = mapped_column(ForeignKey("enquiries.id"))
    trial_booking_id: Mapped[int | None]


class RegistrationEvent(Base):
    __tablename__ = "registration_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    registration_id: Mapped[int] = mapped_column(ForeignKey("registrations.id"), index=True)
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    status: Mapped[str] = mapped_column(String(20))
    reason: Mapped[str | None] = mapped_column(String(500))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EnrolmentSignature(Base):
    """A versioned, timestamped signature on the enrolment declaration.

    The form text is identified by version and SHA-256 digest so later wording
    changes never rewrite what a signer agreed to.
    """

    __tablename__ = "enrolment_signatures"
    __table_args__ = (
        CheckConstraint("signer_relation IN ('self', 'parent', 'guardian')", name="signer_relation"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    form_version: Mapped[str] = mapped_column(String(32))
    form_sha256: Mapped[str] = mapped_column(String(64))
    signer_name: Mapped[str] = mapped_column(String(120))
    signer_relation: Mapped[str] = mapped_column(String(12))
    signature_png: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    recorded_by_account_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    signed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
