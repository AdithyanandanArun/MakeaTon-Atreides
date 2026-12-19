"""Catalogue courses, immutable published versions, and purchased enrolments."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Course(Base):
    """Stable catalogue identity retained for existing billing integrations."""

    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    category: Mapped[str]
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    duration_days: Mapped[int]
    lesson_count: Mapped[int]
    curriculum: Mapped[str]
    requirements: Mapped[str]
    additional: Mapped[bool]
    active: Mapped[bool]


class CourseVersion(Base):
    """Immutable snapshot of the terms offered by one catalogue course."""

    __tablename__ = "course_versions"
    __table_args__ = (
        UniqueConstraint("course_id", "version", name="uq_course_versions_course_version"),
        CheckConstraint("version > 0", name="version_positive"),
        CheckConstraint("price >= 0", name="price_nonnegative"),
        CheckConstraint("duration_days > 0", name="duration_positive"),
        CheckConstraint("lesson_count >= 0", name="lesson_count_nonnegative"),
        CheckConstraint("pricing_unit IN ('package', 'per_lesson')", name="pricing_unit_valid"),
        CheckConstraint("simulator_sessions >= 0", name="simulator_sessions_nonnegative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), nullable=False
    )
    version: Mapped[int] = mapped_column(nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    pricing_unit: Mapped[str] = mapped_column(String(16), nullable=False, default="package")
    duration_days: Mapped[int] = mapped_column(nullable=False)
    lesson_count: Mapped[int] = mapped_column(nullable=False)
    vehicle_categories: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    lesson_types: Mapped[list[dict]] = mapped_column(JSON, nullable=False)
    included_services: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    theory_components: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    simulator_sessions: Mapped[int] = mapped_column(nullable=False, default=0)
    prerequisites: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    curriculum_items: Mapped[list[dict]] = mapped_column(JSON, nullable=False)
    curriculum: Mapped[str] = mapped_column(String, nullable=False)
    requirements: Mapped[str] = mapped_column(String, nullable=False)
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("operations_accounts.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CourseEnrolment(Base):
    """A learner's purchase, including the exact course terms and credit buckets."""

    __tablename__ = "course_enrolments"
    __table_args__ = (
        CheckConstraint("purchased_price >= 0", name="purchased_price_nonnegative"),
        CheckConstraint(
            "status IN ('active', 'completed', 'cancelled')", name="status_valid"
        ),
        Index("ix_course_enrolments_student_status", "student_id", "status"),
        Index("ix_course_enrolments_course_version", "course_id", "course_version_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id", ondelete="RESTRICT"), nullable=False
    )
    course_id: Mapped[int] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), nullable=False
    )
    course_version_id: Mapped[int] = mapped_column(
        ForeignKey("course_versions.id", ondelete="RESTRICT"), nullable=False
    )
    vehicle_categories: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    purchased_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    purchased_terms: Mapped[dict] = mapped_column(JSON, nullable=False)
    credits_total: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False)
    credits_remaining: Mapped[dict[str, int]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    purchased_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    created_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("operations_accounts.id", ondelete="SET NULL")
    )
