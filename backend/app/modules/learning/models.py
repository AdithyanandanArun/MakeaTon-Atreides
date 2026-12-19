"""Persist learning resources, assignments, completions, question bank, exams and graded attempts."""
from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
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

    journey_stage: Mapped[str | None] = mapped_column(String(32), nullable=True)
    language: Mapped[str] = mapped_column(String(16), nullable=False, default="en", server_default="en")
    source_publisher: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    verified_at: Mapped[date | None] = mapped_column(Date, nullable=True)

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
        CheckConstraint(
            "journey_stage IS NULL OR journey_stage IN ('pre_ll_theory', 'practical_training', 'driving_test_prep')",
            name="learning_resource_journey_stage_valid",
        ),
        Index("ix_learning_resources_type_archived", "resource_type", "is_archived"),
        Index("ix_learning_resources_topic", "topic"),
        Index("ix_learning_resources_stage", "journey_stage"),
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


class LearningQuestion(Base):
    """Store multiple-choice and road-sign questions with server-side answer keys and explanations."""

    __tablename__ = "learning_questions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    question_type: Mapped[str] = mapped_column(String(24), nullable=False, default="mcq")
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    correct_option_index: Mapped[int] = mapped_column(Integer, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    topic: Mapped[str] = mapped_column(String(100), nullable=False, default="general")
    vehicle_category: Mapped[str] = mapped_column(String(32), nullable=False, default="both")
    difficulty: Mapped[str] = mapped_column(String(16), nullable=False, default="medium")
    road_sign_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    road_sign_image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    source_publisher: Mapped[str | None] = mapped_column(String(200), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    __table_args__ = (
        CheckConstraint(
            "question_type IN ('mcq', 'road_sign')",
            name="learning_question_type_valid",
        ),
        CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler', 'both')",
            name="learning_question_vehicle_category_valid",
        ),
        CheckConstraint(
            "difficulty IN ('easy', 'medium', 'hard')",
            name="learning_question_difficulty_valid",
        ),
        CheckConstraint("correct_option_index >= 0", name="learning_question_correct_idx_nonneg"),
        Index("ix_learning_questions_topic_active", "topic", "is_active"),
        Index("ix_learning_questions_type", "question_type"),
    )


class LearningExam(Base):
    """Define road-sign quizzes, timed practice exams and learner's licence mock tests."""

    __tablename__ = "learning_exams"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    exam_type: Mapped[str] = mapped_column(String(32), nullable=False)
    vehicle_category: Mapped[str] = mapped_column(String(32), nullable=False, default="both")
    time_limit_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    pass_score_pct: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    exam_questions: Mapped[list["LearningExamQuestion"]] = relationship(
        back_populates="exam",
        cascade="all, delete-orphan",
        order_by="LearningExamQuestion.position",
    )
    attempts: Mapped[list["LearningExamAttempt"]] = relationship(
        back_populates="exam", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(
            "exam_type IN ('road_sign_quiz', 'practice_exam', 'll_mock_test')",
            name="learning_exam_type_valid",
        ),
        CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler', 'both')",
            name="learning_exam_vehicle_category_valid",
        ),
        CheckConstraint("time_limit_minutes >= 1", name="learning_exam_time_limit_positive"),
        CheckConstraint(
            "pass_score_pct >= 1 AND pass_score_pct <= 100",
            name="learning_exam_pass_score_range",
        ),
        Index("ix_learning_exams_type_archived", "exam_type", "is_archived"),
    )


class LearningExamQuestion(Base):
    """Map ordered questions onto an exam."""

    __tablename__ = "learning_exam_questions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    exam_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_exams.id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_questions.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)

    exam: Mapped[LearningExam] = relationship(back_populates="exam_questions")
    question: Mapped[LearningQuestion] = relationship()

    __table_args__ = (
        UniqueConstraint("exam_id", "question_id", name="uq_learning_exam_question_pair"),
        UniqueConstraint("exam_id", "position", name="uq_learning_exam_question_position"),
        CheckConstraint("position >= 1", name="learning_exam_question_position_positive"),
        Index("ix_learning_exam_questions_exam_id", "exam_id"),
    )


class LearningExamAttempt(Base):
    """Retain every student quiz, practice exam or mock test attempt and server-graded score."""

    __tablename__ = "learning_exam_attempts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    exam_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_exams.id", ondelete="CASCADE"), nullable=False
    )
    student_id: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="in_progress")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    total_questions: Mapped[int] = mapped_column(Integer, nullable=False)
    correct_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    score_pct: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    exam: Mapped[LearningExam] = relationship(back_populates="attempts")
    answers: Mapped[list["LearningExamAnswer"]] = relationship(
        back_populates="attempt", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('in_progress', 'submitted', 'timed_out')",
            name="learning_exam_attempt_status_valid",
        ),
        CheckConstraint("total_questions >= 1", name="learning_exam_attempt_total_positive"),
        CheckConstraint("correct_count >= 0", name="learning_exam_attempt_correct_nonneg"),
        Index("ix_learning_attempts_student_started", "student_id", "started_at"),
        Index("ix_learning_attempts_exam_student", "exam_id", "student_id"),
    )


class LearningExamAnswer(Base):
    """Store each graded answer per attempt so explanations and weak topics persist."""

    __tablename__ = "learning_exam_answers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    attempt_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_exam_attempts.id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("learning_questions.id", ondelete="CASCADE"), nullable=False
    )
    selected_option_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    topic: Mapped[str] = mapped_column(String(100), nullable=False)

    attempt: Mapped[LearningExamAttempt] = relationship(back_populates="answers")
    question: Mapped[LearningQuestion] = relationship()

    __table_args__ = (
        UniqueConstraint("attempt_id", "question_id", name="uq_learning_exam_answer_attempt_q"),
        Index("ix_learning_answers_attempt_id", "attempt_id"),
        Index("ix_learning_answers_topic", "topic"),
    )
