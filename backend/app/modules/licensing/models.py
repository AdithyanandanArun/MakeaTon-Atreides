"""Persist category-specific applications, evidence, tests and issued licences."""

from datetime import date, datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class LicenceKind(StrEnum):
    LEARNER = "learner"
    DRIVING = "driving"


class Application(Base):
    __tablename__ = "licence_applications"
    __table_args__ = (Index(
        "uq_current_application", "student_id", "category", "kind", unique=True,
        postgresql_where=text("status <> 'expired'"), sqlite_where=text("status <> 'expired'"),
    ),)

    responsible_id: Mapped[UUID | None] = mapped_column(ForeignKey("accounts.id"))

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"), index=True)
    category: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="prepared")
    external_reference: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApplicationEvidence(Base):
    __tablename__ = "licence_application_evidence"

    application_id: Mapped[int] = mapped_column(ForeignKey("licence_applications.id"), primary_key=True)
    document_id: Mapped[UUID] = mapped_column(ForeignKey("student_documents.id"), primary_key=True)


class TestAttempt(Base):
    __tablename__ = "licence_test_attempts"
    __table_args__ = (UniqueConstraint("application_id", "number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("licence_applications.id"), index=True)
    number: Mapped[int]
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    location: Mapped[str] = mapped_column(String(180))
    booking_id: Mapped[int | None] = mapped_column(unique=True)
    vehicle_id: Mapped[int | None]
    instructor_id: Mapped[int | None]
    outcome: Mapped[str | None] = mapped_column(String(16))
    failure_reason: Mapped[str | None] = mapped_column(String(500))


class IssuedLicence(Base):
    __tablename__ = "issued_licences"

    application_id: Mapped[int] = mapped_column(ForeignKey("licence_applications.id"), primary_key=True)
    document_id: Mapped[UUID] = mapped_column(ForeignKey("student_documents.id"))
    verified_by: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    number: Mapped[str] = mapped_column(String(100))
    valid_from: Mapped[date]
    valid_until: Mapped[date] = mapped_column(index=True)


class LicenceReview(Base):
    """Private, in-app feedback submitted after a successful test."""

    __tablename__ = "licence_test_reviews"
    __table_args__ = (CheckConstraint("rating BETWEEN 1 AND 5", name="rating_valid"),)

    application_id: Mapped[int] = mapped_column(
        ForeignKey("licence_applications.id", ondelete="CASCADE"), primary_key=True
    )
    rating: Mapped[int]
    feedback: Mapped[str | None] = mapped_column(Text)
    submitted_by: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
