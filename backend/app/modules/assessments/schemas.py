"""Define validated HTTP request and response shapes for practical skill assessments and readiness."""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PracticalVehicleCategory(StrEnum):
    TWO_WHEELER = "two_wheeler"
    FOUR_WHEELER = "four_wheeler"


class TestRecommendation(StrEnum):
    NOT_READY = "not_ready"
    NEEDS_MORE_PRACTICE = "needs_more_practice"
    RECOMMENDED_FOR_TEST = "recommended_for_test"


class ReadinessStatus(StrEnum):
    NOT_READY = "not_ready"
    IN_REVIEW = "in_review"
    READY_FOR_TEST = "ready_for_test"
    DEFERRED = "deferred"


class SkillTrend(StrEnum):
    IMPROVING = "improving"
    STEADY = "steady"
    DECLINING = "declining"


class SkillRubricCreate(BaseModel):
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=2, max_length=150)
    description: str = Field(default="", max_length=1000)
    vehicle_category: PracticalVehicleCategory
    weight: float = Field(default=1.0, gt=0, le=10.0)
    display_order: int = Field(default=10, ge=1, le=200)


class SkillRubricRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    code: str
    name: str
    description: str
    vehicle_category: PracticalVehicleCategory
    weight: float
    display_order: int
    is_active: bool


class SkillRatingInput(BaseModel):
    rubric_item_id: str = Field(min_length=1, max_length=36)
    score: int = Field(ge=1, le=5)
    notes: str | None = Field(default=None, max_length=1000)


class SkillRatingRead(BaseModel):
    rubric_item_id: str
    rubric_code: str
    rubric_name: str
    score: int
    notes: str | None = None


class LessonAssessmentCreate(BaseModel):
    lesson_id: str = Field(min_length=1, max_length=64)
    lesson_status: str = Field(default="completed", max_length=24)
    student_id: str = Field(min_length=1, max_length=64)
    vehicle_category: PracticalVehicleCategory
    lesson_date: datetime | None = None
    objectives: str = Field(min_length=3, max_length=2000)
    suggested_objective: str | None = Field(default=None, max_length=2000)
    override_reason: str | None = Field(default=None, max_length=2000)
    weaknesses: list[str] = Field(default_factory=list, max_length=20)
    feedback: str = Field(min_length=3, max_length=4000)
    next_lesson_focus: str = Field(default="", max_length=2000)
    test_recommendation: TestRecommendation = TestRecommendation.NEEDS_MORE_PRACTICE
    skill_ratings: list[SkillRatingInput] = Field(min_length=1, max_length=30)

    @model_validator(mode="after")
    def validate_unique_rubrics_and_completed(self) -> "LessonAssessmentCreate":
        if self.lesson_status.strip().lower() != "completed":
            raise ValueError("Assessments can only be recorded against completed lessons.")
        if self.suggested_objective and self.objectives.strip() != self.suggested_objective.strip() and len((self.override_reason or "").strip()) < 3:
            raise ValueError("Explain why the suggested objective was changed.")
        ids = [r.rubric_item_id for r in self.skill_ratings]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate rubric_item_id entries are not allowed in one assessment.")
        return self


class LessonFeedbackUpdate(BaseModel):
    feedback: str = Field(min_length=3, max_length=4000)
    next_lesson_focus: str = Field(default="", max_length=2000)


class LessonAssessmentRead(BaseModel):
    id: str
    lesson_id: str
    lesson_status: str
    student_id: str
    instructor_id: str
    instructor_name: str | None = None
    vehicle_category: PracticalVehicleCategory
    lesson_date: datetime
    objectives: str
    suggested_objective: str | None = None
    override_reason: str | None = None
    weaknesses: list[str]
    feedback: str
    next_lesson_focus: str
    test_recommendation: TestRecommendation
    lesson_average_score: float
    skill_ratings: list[SkillRatingRead]
    created_at: datetime


class SkillMasteryItem(BaseModel):
    rubric_item_id: str
    rubric_code: str
    rubric_name: str
    vehicle_category: PracticalVehicleCategory
    weight: float
    latest_score: int | None = None
    average_score: float | None = None
    mastery_pct: float
    times_rated: int
    trend: SkillTrend
    is_weak: bool


class RecurringWeakness(BaseModel):
    weakness: str
    occurrences: int


class PracticalMasterySummary(BaseModel):
    """Separate skill mastery calculation (distinct from driving test readiness approval)."""

    student_id: str
    vehicle_category: PracticalVehicleCategory
    assessed_lessons_count: int
    overall_mastery_pct: float
    skills: list[SkillMasteryItem]
    weak_skills: list[SkillMasteryItem]
    recurring_weaknesses: list[RecurringWeakness]
    last_assessed_at: datetime | None = None


class ReadinessDecisionCreate(BaseModel):
    vehicle_category: PracticalVehicleCategory
    status: ReadinessStatus
    rationale: str = Field(min_length=3, max_length=2000)
    source_assessment_id: str | None = Field(default=None, max_length=36)


class ReadinessDecisionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    student_id: str
    vehicle_category: PracticalVehicleCategory
    status: ReadinessStatus
    recommended_by: str
    recommended_by_name: str | None = None
    rationale: str
    mastery_snapshot_pct: float
    source_assessment_id: str | None = None
    created_at: datetime


class DrivingReadinessSummary(BaseModel):
    """Published readiness contract for licensing (Issue #6), operations and dashboards."""

    student_id: str
    vehicle_category: PracticalVehicleCategory
    readiness_status: ReadinessStatus
    is_recommended_for_driving_test: bool
    latest_lesson_recommendation: TestRecommendation | None = None
    overall_mastery_pct: float
    assessed_lessons_count: int
    last_assessed_at: datetime | None = None
    latest_decision: ReadinessDecisionRead | None = None
    history: list[ReadinessDecisionRead]


class HandoffCreate(BaseModel):
    note: str = Field(min_length=3, max_length=2000)

    @model_validator(mode="after")
    def validate_note(self):
        self.note = self.note.strip()
        if len(self.note) < 3:
            raise ValueError("Enter at least three characters.")
        return self


class HandoffRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    assessment_id: str
    instructor_id: str
    note: str
    created_at: datetime
