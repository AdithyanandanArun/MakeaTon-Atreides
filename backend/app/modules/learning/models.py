"""Persist learning resources, course enrolment references, assignments and completions."""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _uuid() -> str:
    return str(uuid4())


class LearningResource(Base):
    """Store YouTube videos, PDFs, theory lessons, traffic rules and road signs."""

    __tablename__ = "learning_resources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    resource_type: Mapped[str] = mapped_column(String(32), nullable=False)
    vehicle_category: Mapped[str] = mapped_column(String(32), nullable=False, default="both")
    topic: Mapped[str] = mapped_column(String(100), nullable=False, default="general")

    youtube_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    youtube_video_id: Mapped[str | None] = mapped_column(String(32), nullable=True)

    pdf_storage_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    pdf_filename: Mapped[str | None] = mapped_column(String(255), nullable=True)
    pdf_content_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    pdf_size_bytes: Mapped[int | None] = mapped_column(Integer, nullable=True)

    content_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    road_sign_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    road_sign_category: Mapped[str | None] = mapped_column(String(64), nullable=True)

    estimated_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    assignments: Mapped[list["LearningResourceAssignment"]] = relationship(
        back_populates="resource", cascade="all, delete-orphan"
    )
    completions: Mapped[list["LearningResourceCompletion"]] = relationship(
        back_populates="resource", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(
            "resource_type IN ('youtube', 'pdf', 'theory_lesson', 'traffic_rule', 'road_sign')",
            name="learning_resource_type_valid",
        ),
        CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler', 'both')",
            name="learning_resource_vehicle_category_valid",
        ),
        CheckConstraint("estimated_minutes >= 1", name="learning_resource_minutes_positive"),
        Index("ix_learning_resources_type_archived", "resource_type", "is_archived"),
        Index("ix_learning_resources_topic", "topic"),
    )


class LearningCourseEnrolment(Base):
    """Bridge reference mapping students to active courses from registration/operations."""

    __tablename__ = "learning_course_enrolments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(64), nullable=False)
    course_id: Mapped[str] = mapped_column(String(64), nullable=False)
    vehicle_category: Mapped[str] = mapped_column(String(32), nullable=False, default="both")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    enrolled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    __table_args__ = (
        UniqueConstraint("student_id", "course_id", name="uq_learning_enrolment_student_course"),
        CheckConstraint(
            "status IN ('active', 'completed', 'dropped')",
            name="learning_enrolment_status_valid",
        ),
        CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler', 'both')",
            name="learning_enrolment_vehicle_category_valid",
        ),
        Index("ix_learning_enrolments_student_status", "student_id", "status"),
        Index("ix_learning_enrolments_course_status", "course_id", "status"),
    )


class LearningResourceAssignment(Base):
    """Assign a learning resource either directly to a student or to an entire course."""

    __tablename__ = "learning_resource_assignments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    resource_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_resources.id", ondelete="CASCADE"), nullable=False
    )
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)
    student_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    course_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    assigned_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    resource: Mapped[LearningResource] = relationship(back_populates="assignments")

    __table_args__ = (
        UniqueConstraint(
            "resource_id", "student_id", name="uq_learning_assignment_resource_student"
        ),
        UniqueConstraint(
            "resource_id", "course_id", name="uq_learning_assignment_resource_course"
        ),
        CheckConstraint(
            "(target_type = 'student' AND student_id IS NOT NULL AND course_id IS NULL) OR "
            "(target_type = 'course' AND course_id IS NOT NULL AND student_id IS NULL)",
            name="learning_assignment_target_valid",
        ),
        Index("ix_learning_assignments_student_id", "student_id"),
        Index("ix_learning_assignments_course_id", "course_id"),
        Index("ix_learning_assignments_resource_id", "resource_id"),
    )


class LearningResourceCompletion(Base):
    """Track one canonical completion state per (student, resource) regardless of assignment overlap."""

    __tablename__ = "learning_resource_completions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_resources.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="not_started")
    progress_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    resource: Mapped[LearningResource] = relationship(back_populates="completions")

    __table_args__ = (
        UniqueConstraint(
            "student_id", "resource_id", name="uq_learning_completion_student_resource"
        ),
        CheckConstraint(
            "status IN ('not_started', 'in_progress', 'completed')",
            name="learning_completion_status_valid",
        ),
        CheckConstraint(
            "progress_percent >= 0 AND progress_percent <= 100",
            name="learning_completion_progress_range",
        ),
        Index("ix_learning_completions_student_status", "student_id", "status"),
    )
