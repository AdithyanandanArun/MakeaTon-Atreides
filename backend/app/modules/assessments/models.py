"""Persist 2W/4W skill rubrics, per-lesson assessments, instructor feedback and driving readiness history."""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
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


class SkillRubricItem(Base):
    """Define evaluable practical driving skills for two-wheelers and four-wheelers."""

    __tablename__ = "skill_rubric_items"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    vehicle_category: Mapped[str] = mapped_column(String(32), nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (
        CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler')",
            name="skill_rubric_vehicle_category_valid",
        ),
        CheckConstraint("weight > 0", name="skill_rubric_weight_positive"),
        Index("ix_skill_rubric_category_order", "vehicle_category", "display_order"),
    )


class LessonAssessment(Base):
    """Persist per-lesson instructor observations, objectives, weaknesses and test recommendations."""

    __tablename__ = "lesson_assessments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    lesson_id: Mapped[str] = mapped_column(String(64), nullable=False)
    lesson_status: Mapped[str] = mapped_column(String(24), nullable=False, default="completed")
    student_id: Mapped[str] = mapped_column(String(64), nullable=False)
    instructor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    instructor_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    vehicle_category: Mapped[str] = mapped_column(String(32), nullable=False)
    lesson_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    objectives: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_objective: Mapped[str | None] = mapped_column(Text, nullable=True)
    override_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    weaknesses: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    feedback: Mapped[str] = mapped_column(Text, nullable=False)
    next_lesson_focus: Mapped[str] = mapped_column(Text, nullable=False, default="")
    test_recommendation: Mapped[str] = mapped_column(
        String(32), nullable=False, default="needs_more_practice"
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    skill_ratings: Mapped[list["LessonSkillRating"]] = relationship(
        back_populates="assessment", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("lesson_id", "student_id", name="uq_lesson_assessment_lesson_student"),
        CheckConstraint(
            "lesson_status = 'completed'",
            name="lesson_assessment_requires_completed_lesson",
        ),
        CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler')",
            name="lesson_assessment_vehicle_category_valid",
        ),
        CheckConstraint(
            "test_recommendation IN ('not_ready', 'needs_more_practice', 'recommended_for_test')",
            name="lesson_assessment_recommendation_valid",
        ),
        Index("ix_lesson_assessments_student_date", "student_id", "lesson_date"),
        Index("ix_lesson_assessments_instructor", "instructor_id"),
    )


class LessonSkillRating(Base):
    """Store a 1-5 practical rating per skill rubric item for a completed lesson."""

    __tablename__ = "lesson_skill_ratings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    assessment_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("lesson_assessments.id", ondelete="CASCADE"), nullable=False
    )
    rubric_item_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("skill_rubric_items.id", ondelete="RESTRICT"), nullable=False
    )
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    assessment: Mapped[LessonAssessment] = relationship(back_populates="skill_ratings")
    rubric_item: Mapped[SkillRubricItem] = relationship()

    __table_args__ = (
        UniqueConstraint("assessment_id", "rubric_item_id", name="uq_lesson_skill_rating_pair"),
        CheckConstraint("score >= 1 AND score <= 5", name="lesson_skill_rating_score_range"),
        Index("ix_lesson_skill_ratings_assessment", "assessment_id"),
    )


class DrivingReadinessRecord(Base):
    """Track explicit driving-test readiness approvals independently from raw skill mastery."""

    __tablename__ = "driving_readiness_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    student_id: Mapped[str] = mapped_column(String(64), nullable=False)
    vehicle_category: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    recommended_by: Mapped[str] = mapped_column(String(64), nullable=False)
    recommended_by_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    mastery_snapshot_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    source_assessment_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("lesson_assessments.id", name="fk_readiness_source_assessment", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (
        CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler')",
            name="driving_readiness_vehicle_category_valid",
        ),
        CheckConstraint(
            "status IN ('not_ready', 'in_review', 'ready_for_test', 'deferred')",
            name="driving_readiness_status_valid",
        ),
        Index("ix_driving_readiness_student_cat_created", "student_id", "vehicle_category", "created_at"),
    )


class CoachingHandoff(Base):
    """Append-only private observations for the next assigned instructor."""

    __tablename__ = "coaching_handoffs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    assessment_id: Mapped[str] = mapped_column(String(36), ForeignKey("lesson_assessments.id", ondelete="CASCADE"), nullable=False)
    student_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    instructor_id: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
