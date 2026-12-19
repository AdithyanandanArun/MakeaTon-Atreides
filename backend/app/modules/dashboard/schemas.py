"""Define validated HTTP request and response shapes for journey stages and student progress reports."""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.modules.assessments.schemas import LessonAssessmentRead, PracticalVehicleCategory, ReadinessStatus
from app.modules.learning.schemas import LearningCompletionSummary, TheoryProgressRead, VehicleCategory


class StageKey(StrEnum):
    REGISTRATION = "registration"
    DOCUMENTS = "documents"
    LEARNERS_LICENCE = "learners_licence"
    PRACTICAL_TRAINING = "practical_training"
    DRIVING_TEST = "driving_test"
    LICENCE_ISSUANCE = "licence_issuance"


class StageStatus(StrEnum):
    COMPLETED = "completed"
    CURRENT = "current"
    ATTENTION_NEEDED = "attention_needed"
    UPCOMING = "upcoming"


class BookingSnapshot(BaseModel):
    booking_id: str
    scheduled_at: datetime
    instructor_id: str | None = None
    instructor_name: str | None = None
    vehicle_category: str = "four_wheeler"
    route_name: str | None = None
    pickup_point: str | None = None
    dropoff_point: str | None = None
    status: str = "confirmed"


class CreditsSnapshot(BaseModel):
    total_credits: int = 0
    used_credits: int = 0
    remaining_credits: int = 0
    amount_paid: float = 0.0
    amount_due: float = 0.0
    currency: str = "INR"


class AppointmentSnapshot(BaseModel):
    appointment_type: str  # learners_licence | driving_test | trial
    scheduled_at: datetime
    location: str | None = None
    reference_number: str | None = None
    status: str = "scheduled"


class LifecycleSnapshotUpsert(BaseModel):
    student_name: str | None = Field(default=None, max_length=150)
    vehicle_category: VehicleCategory = VehicleCategory.FOUR_WHEELER
    registration_status: str = Field(default="enrolled", max_length=32)
    documents_status: str = Field(default="missing", max_length=32)
    pending_documents: list[str] = Field(default_factory=list, max_length=20)
    learners_licence_status: str = Field(default="not_started", max_length=32)
    learners_licence_attempts: int = Field(default=0, ge=0, le=20)
    learners_licence_number: str | None = Field(default=None, max_length=64)
    learners_licence_appointment_at: datetime | None = None
    practical_lessons_completed: int = Field(default=0, ge=0, le=500)
    practical_lessons_required: int = Field(default=15, ge=1, le=200)
    driving_test_status: str = Field(default="not_started", max_length=32)
    driving_test_attempts: int = Field(default=0, ge=0, le=20)
    driving_test_appointment_at: datetime | None = None
    driving_test_last_result: str | None = Field(default=None, max_length=24)
    licence_issued: bool = False
    licence_number: str | None = Field(default=None, max_length=64)
    licence_issued_at: datetime | None = None
    assigned_instructor_id: str | None = Field(default=None, max_length=64)
    assigned_instructor_name: str | None = Field(default=None, max_length=150)
    next_booking: BookingSnapshot | None = None
    credits_summary: CreditsSnapshot | None = None
    upcoming_appointments: list[AppointmentSnapshot] = Field(default_factory=list, max_length=20)


class LifecycleSnapshotRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    student_id: str
    student_name: str | None = None
    vehicle_category: VehicleCategory
    registration_status: str
    documents_status: str
    pending_documents: list[str]
    learners_licence_status: str
    learners_licence_attempts: int
    learners_licence_number: str | None = None
    learners_licence_appointment_at: datetime | None = None
    practical_lessons_completed: int
    practical_lessons_required: int
    driving_test_status: str
    driving_test_attempts: int
    driving_test_appointment_at: datetime | None = None
    driving_test_last_result: str | None = None
    licence_issued: bool
    licence_number: str | None = None
    licence_issued_at: datetime | None = None
    assigned_instructor_id: str | None = None
    assigned_instructor_name: str | None = None
    next_booking: dict[str, object] | None = None
    credits_summary: dict[str, object] | None = None
    upcoming_appointments: list[dict[str, object]] = Field(default_factory=list)
    updated_at: datetime


class JourneyStageItem(BaseModel):
    key: StageKey
    order: int
    label: str
    status: StageStatus
    summary: str
    attempt_count: int = 0
    is_repeat_attempt: bool = False
    pending_actions: list[str] = Field(default_factory=list)


class JourneyProgressRead(BaseModel):
    student_id: str
    student_name: str | None = None
    vehicle_category: VehicleCategory
    current_stage: StageKey
    completed_stages_count: int
    total_stages: int = 6
    overall_journey_pct: float
    is_new_enrolment: bool
    has_missing_lifecycle_data: bool
    stages: list[JourneyStageItem]
    pending_actions: list[str]


class SkillChartPoint(BaseModel):
    rubric_code: str
    label: str
    mastery_pct: float
    latest_score: int | None = None
    average_score: float | None = None
    trend: str
    is_weak: bool


class TheoryChartPoint(BaseModel):
    attempt_id: str
    exam_title: str
    exam_type: str
    score_pct: float
    passed: bool
    submitted_at: datetime | None = None


class ReadinessIndicators(BaseModel):
    theory_ready: bool
    mock_test_passed: bool
    practical_mastery_pct: float
    practical_readiness_status: ReadinessStatus
    recommended_for_driving_test: bool


class LessonCountsSummary(BaseModel):
    completed_lessons: int
    required_lessons: int
    assessed_lessons: int
    completion_pct: float


class StudentProgressReportRead(BaseModel):
    """Comprehensive student progress report handling missing data, repeat attempts and new enrolments."""

    generated_at: datetime
    student_id: str
    student_name: str | None = None
    vehicle_category: PracticalVehicleCategory
    journey: JourneyProgressRead
    lesson_counts: LessonCountsSummary
    readiness: ReadinessIndicators
    learning_summary: LearningCompletionSummary
    theory_progress: TheoryProgressRead
    skill_chart: list[SkillChartPoint]
    theory_chart: list[TheoryChartPoint]
    assessment_history: list[LessonAssessmentRead]
    data_completeness_notes: list[str]


class StudentDashboardRead(BaseModel):
    school_timezone: str
    """Unified student dashboard aggregating lifecycle, booking, billing, theory, mastery, readiness and feedback."""

    generated_at: datetime
    student_id: str
    student_name: str | None = None
    vehicle_category: PracticalVehicleCategory

    registration_status: str
    documents_status: str
    pending_documents: list[str]
    learners_licence_status: str
    learners_licence_number: str | None = None
    learners_licence_attempts: int
    driving_test_status: str
    driving_test_attempts: int
    driving_test_last_result: str | None = None
    licence_issued: bool
    licence_number: str | None = None

    next_lesson: BookingSnapshot | None = None
    upcoming_appointments: list[AppointmentSnapshot] = Field(default_factory=list)
    credits: CreditsSnapshot

    journey: JourneyProgressRead
    lesson_counts: LessonCountsSummary
    learning_summary: LearningCompletionSummary
    theory_progress: TheoryProgressRead
    readiness: ReadinessIndicators
    skill_chart: list[SkillChartPoint]
    theory_chart: list[TheoryChartPoint]
    recent_feedback: list[LessonAssessmentRead]
    unread_notifications: int


class InstructorActionLinks(BaseModel):
    assessment_url: str
    assign_resource_url: str
    readiness_url: str
    progress_report_url: str


class TimetableSlotItem(BaseModel):
    booking_id: str
    student_id: str
    student_name: str | None = None
    scheduled_at: datetime
    vehicle_category: str
    route_name: str | None = None
    pickup_point: str | None = None
    dropoff_point: str | None = None
    status: str = "confirmed"
    weaknesses: list[str] = Field(default_factory=list)
    readiness_status: ReadinessStatus
    action_links: InstructorActionLinks


class InstructorStudentCard(BaseModel):
    student_id: str
    student_name: str | None = None
    vehicle_category: PracticalVehicleCategory
    current_stage: StageKey
    overall_journey_pct: float
    completed_lessons: int
    required_lessons: int
    practical_mastery_pct: float
    readiness_status: ReadinessStatus
    recommended_for_driving_test: bool
    theory_avg_score_pct: float
    weak_topics: list[str] = Field(default_factory=list)
    recurring_weaknesses: list[str] = Field(default_factory=list)
    prior_lessons_count: int
    other_instructors_feedback_count: int
    latest_feedback_summary: str | None = None
    latest_feedback_by: str | None = None
    next_lesson_focus: str | None = None
    next_booking: BookingSnapshot | None = None
    action_links: InstructorActionLinks


class InstructorDashboardRead(BaseModel):
    school_timezone: str
    generated_at: datetime
    instructor_id: str
    instructor_name: str | None = None
    assigned_students_count: int
    assigned_students: list[InstructorStudentCard]
    upcoming_timetable: list[TimetableSlotItem]
    unread_notifications: int


class InstructorHandoverRead(BaseModel):
    """Cross-instructor handover dossier for an authorized instructor inspecting a student."""

    generated_at: datetime
    student_id: str
    student_name: str | None = None
    vehicle_category: PracticalVehicleCategory
    journey: JourneyProgressRead
    prior_lesson_history: list[LessonAssessmentRead]
    feedback_from_other_instructors: list[LessonAssessmentRead]
    weak_skills: list[str]
    recurring_weaknesses: list[str]
    weak_theory_topics: list[str]
    practical_mastery_pct: float
    readiness_status: ReadinessStatus
    recommended_for_driving_test: bool
    learning_summary: LearningCompletionSummary
    next_booking: BookingSnapshot | None = None
    action_links: InstructorActionLinks


