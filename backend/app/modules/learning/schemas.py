"""Define validated HTTP request and response shapes for learning centre and exam endpoints."""
from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ResourceType(StrEnum):
    YOUTUBE = "youtube"
    PDF = "pdf"
    THEORY_LESSON = "theory_lesson"
    TRAFFIC_RULE = "traffic_rule"
    ROAD_SIGN = "road_sign"


class JourneyStage(StrEnum):
    PRE_LL_THEORY = "pre_ll_theory"
    PRACTICAL_TRAINING = "practical_training"
    DRIVING_TEST_PREP = "driving_test_prep"


class VehicleCategory(StrEnum):
    TWO_WHEELER = "two_wheeler"
    FOUR_WHEELER = "four_wheeler"
    BOTH = "both"


class AssignmentTargetType(StrEnum):
    STUDENT = "student"
    COURSE = "course"


class EnrolmentStatus(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"
    DROPPED = "dropped"


class CompletionStatus(StrEnum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class QuestionType(StrEnum):
    MCQ = "mcq"
    ROAD_SIGN = "road_sign"


class QuestionDifficulty(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class ExamType(StrEnum):
    ROAD_SIGN_QUIZ = "road_sign_quiz"
    PRACTICE_EXAM = "practice_exam"
    LL_MOCK_TEST = "ll_mock_test"


class AttemptStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    SUBMITTED = "submitted"
    TIMED_OUT = "timed_out"


class ResourceCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)
    resource_type: ResourceType
    vehicle_category: VehicleCategory = VehicleCategory.BOTH
    topic: str = Field(default="general", min_length=1, max_length=100)
    youtube_url: str | None = Field(default=None, max_length=500)
    content_body: str | None = Field(default=None, max_length=50000)
    road_sign_code: str | None = Field(default=None, max_length=64)
    road_sign_category: str | None = Field(default=None, max_length=64)
    journey_stage: JourneyStage | None = None
    language: str = Field(default="en", min_length=2, max_length=16)
    source_publisher: str | None = Field(default=None, max_length=200)
    source_url: str | None = Field(default=None, max_length=500)
    verified_at: date | None = None
    estimated_minutes: int = Field(default=10, ge=1, le=300)
    is_published: bool = True

    @model_validator(mode="after")
    def validate_type_fields(self) -> "ResourceCreate":
        if self.resource_type == ResourceType.YOUTUBE and not self.youtube_url:
            raise ValueError("youtube_url is required for youtube resources.")
        if self.resource_type in {
            ResourceType.THEORY_LESSON,
            ResourceType.TRAFFIC_RULE,
            ResourceType.ROAD_SIGN,
        } and not (self.content_body and self.content_body.strip()):
            raise ValueError(f"content_body is required for {self.resource_type.value} resources.")
        if self.source_url and not self.source_url.strip().startswith(("http://", "https://")):
            raise ValueError("source_url must start with http:// or https://.")
        return self


class ResourceUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    vehicle_category: VehicleCategory | None = None
    topic: str | None = Field(default=None, min_length=1, max_length=100)
    youtube_url: str | None = Field(default=None, max_length=500)
    content_body: str | None = Field(default=None, max_length=50000)
    road_sign_code: str | None = Field(default=None, max_length=64)
    road_sign_category: str | None = Field(default=None, max_length=64)
    journey_stage: JourneyStage | None = None
    language: str | None = Field(default=None, min_length=2, max_length=16)
    source_publisher: str | None = Field(default=None, max_length=200)
    source_url: str | None = Field(default=None, max_length=500)
    verified_at: date | None = None
    estimated_minutes: int | None = Field(default=None, ge=1, le=300)
    is_published: bool | None = None
    is_archived: bool | None = None

    @model_validator(mode="after")
    def validate_source_url(self) -> "ResourceUpdate":
        if self.source_url and not self.source_url.strip().startswith(("http://", "https://")):
            raise ValueError("source_url must start with http:// or https://.")
        return self


class ResourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    description: str
    resource_type: ResourceType
    vehicle_category: VehicleCategory
    topic: str
    youtube_url: str | None = None
    youtube_video_id: str | None = None
    pdf_filename: str | None = None
    pdf_content_type: str | None = None
    pdf_size_bytes: int | None = None
    has_pdf: bool = False
    content_body: str | None = None
    road_sign_code: str | None = None
    road_sign_category: str | None = None
    journey_stage: JourneyStage | None = None
    language: str = "en"
    source_publisher: str | None = None
    source_url: str | None = None
    verified_at: date | None = None
    estimated_minutes: int
    is_published: bool
    is_archived: bool
    created_by: str
    created_at: datetime
    updated_at: datetime


class EnrolmentSyncRequest(BaseModel):
    student_id: str = Field(min_length=1, max_length=64)
    course_id: str = Field(min_length=1, max_length=64)
    vehicle_category: VehicleCategory = VehicleCategory.BOTH
    status: EnrolmentStatus = EnrolmentStatus.ACTIVE


class EnrolmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    student_id: str
    course_id: str
    vehicle_category: VehicleCategory
    status: EnrolmentStatus
    enrolled_at: datetime
    updated_at: datetime


class AssignmentCreate(BaseModel):
    resource_id: str = Field(min_length=1, max_length=36)
    target_type: AssignmentTargetType
    student_id: str | None = Field(default=None, min_length=1, max_length=64)
    course_id: str | None = Field(default=None, min_length=1, max_length=64)
    due_at: datetime | None = None
    notes: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def validate_target(self) -> "AssignmentCreate":
        if self.target_type == AssignmentTargetType.STUDENT:
            if not self.student_id or self.course_id is not None:
                raise ValueError("Provide student_id (and omit course_id) for student assignments.")
        elif self.target_type == AssignmentTargetType.COURSE:
            if not self.course_id or self.student_id is not None:
                raise ValueError("Provide course_id (and omit student_id) for course assignments.")
        return self


class AssignmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    resource_id: str
    target_type: AssignmentTargetType
    student_id: str | None = None
    course_id: str | None = None
    due_at: datetime | None = None
    notes: str | None = None
    assigned_by: str
    created_at: datetime
    updated_at: datetime


class AssignmentSource(BaseModel):
    assignment_id: str
    target_type: AssignmentTargetType
    course_id: str | None = None
    due_at: datetime | None = None
    notes: str | None = None
    assigned_by: str


class CompletionUpdate(BaseModel):
    status: CompletionStatus
    progress_percent: int | None = Field(default=None, ge=0, le=100)


class CompletionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    student_id: str
    resource_id: str
    status: CompletionStatus
    progress_percent: int
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime | None = None


class StudentAssignedResourceRead(BaseModel):
    resource: ResourceRead
    due_at: datetime | None = None
    assignment_sources: list[AssignmentSource]
    completion: CompletionRead


class LearningCompletionSummary(BaseModel):
    student_id: str
    total_assigned: int
    completed_count: int
    in_progress_count: int
    not_started_count: int
    completion_rate_pct: float


# --- Issue #22: Question bank, quizzes, practice exams and LL mock tests ---


class QuestionCreate(BaseModel):
    question_type: QuestionType = QuestionType.MCQ
    prompt: str = Field(min_length=5, max_length=2000)
    options: list[str] = Field(min_length=2, max_length=6)
    correct_option_index: int = Field(ge=0)
    explanation: str = Field(min_length=3, max_length=3000)
    topic: str = Field(default="general", min_length=1, max_length=100)
    vehicle_category: VehicleCategory = VehicleCategory.BOTH
    difficulty: QuestionDifficulty = QuestionDifficulty.MEDIUM
    road_sign_code: str | None = Field(default=None, max_length=64)
    road_sign_image_url: str | None = Field(default=None, max_length=500)
    source_publisher: str | None = Field(default=None, max_length=200)
    source_url: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_options_and_index(self) -> "QuestionCreate":
        cleaned = [opt.strip() for opt in self.options if opt and opt.strip()]
        if len(cleaned) != len(self.options):
            raise ValueError("All answer options must be non-empty.")
        if self.correct_option_index >= len(self.options):
            raise ValueError("correct_option_index must refer to one of the provided options.")
        if self.source_url and not self.source_url.strip().startswith(("http://", "https://")):
            raise ValueError("source_url must start with http:// or https://.")
        return self


class QuestionUpdate(BaseModel):
    prompt: str | None = Field(default=None, min_length=5, max_length=2000)
    options: list[str] | None = Field(default=None, min_length=2, max_length=6)
    correct_option_index: int | None = Field(default=None, ge=0)
    explanation: str | None = Field(default=None, min_length=3, max_length=3000)
    topic: str | None = Field(default=None, min_length=1, max_length=100)
    vehicle_category: VehicleCategory | None = None
    difficulty: QuestionDifficulty | None = None
    road_sign_code: str | None = Field(default=None, max_length=64)
    road_sign_image_url: str | None = Field(default=None, max_length=500)
    source_publisher: str | None = Field(default=None, max_length=200)
    source_url: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None


class QuestionStaffRead(BaseModel):
    """Full question view for staff authoring (includes answer key and explanation)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    question_type: QuestionType
    prompt: str
    options: list[str]
    correct_option_index: int
    explanation: str
    topic: str
    vehicle_category: VehicleCategory
    difficulty: QuestionDifficulty
    road_sign_code: str | None = None
    road_sign_image_url: str | None = None
    source_publisher: str | None = None
    source_url: str | None = None
    is_active: bool
    created_by: str
    created_at: datetime
    updated_at: datetime


class ExamQuestionPrompt(BaseModel):
    """Sanitized question prompt shown to students BEFORE submission (no answer key or explanation)."""

    question_id: str
    position: int
    question_type: QuestionType
    prompt: str
    options: list[str]
    topic: str
    road_sign_code: str | None = None
    road_sign_image_url: str | None = None


class ExamCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)
    exam_type: ExamType
    vehicle_category: VehicleCategory = VehicleCategory.BOTH
    time_limit_minutes: int = Field(default=15, ge=1, le=180)
    pass_score_pct: int = Field(default=60, ge=1, le=100)
    question_ids: list[str] = Field(min_length=1, max_length=100)
    is_published: bool = True

    @model_validator(mode="after")
    def validate_unique_questions(self) -> "ExamCreate":
        if len(set(self.question_ids)) != len(self.question_ids):
            raise ValueError("question_ids must not contain duplicates.")
        return self


class ExamRead(BaseModel):
    id: str
    title: str
    description: str
    exam_type: ExamType
    vehicle_category: VehicleCategory
    time_limit_minutes: int
    pass_score_pct: int
    question_count: int
    topics: list[str]
    is_published: bool
    is_archived: bool
    created_by: str
    created_at: datetime
    updated_at: datetime


class AttemptStartRead(BaseModel):
    """Returned when starting or resuming an in-progress attempt (no answer keys leaked)."""

    attempt_id: str
    exam_id: str
    exam_title: str
    exam_type: ExamType
    student_id: str
    status: AttemptStatus
    started_at: datetime
    expires_at: datetime
    time_limit_minutes: int
    pass_score_pct: int
    total_questions: int
    questions: list[ExamQuestionPrompt]


class SubmittedAnswerInput(BaseModel):
    question_id: str = Field(min_length=1, max_length=36)
    selected_option_index: int | None = Field(default=None, ge=0)


class AttemptSubmitRequest(BaseModel):
    answers: list[SubmittedAnswerInput] = Field(default_factory=list)


class GradedQuestionReview(BaseModel):
    question_id: str
    position: int
    question_type: QuestionType
    prompt: str
    options: list[str]
    topic: str
    road_sign_code: str | None = None
    selected_option_index: int | None = None
    correct_option_index: int
    is_correct: bool
    explanation: str


class TopicPerformance(BaseModel):
    topic: str
    total_answered: int
    correct_count: int
    accuracy_pct: float
    is_weak: bool


class AttemptSummaryRead(BaseModel):
    attempt_id: str
    exam_id: str
    exam_title: str
    exam_type: ExamType
    student_id: str
    status: AttemptStatus
    started_at: datetime
    expires_at: datetime
    submitted_at: datetime | None = None
    total_questions: int
    correct_count: int
    score_pct: float
    passed: bool
    pass_score_pct: int


class AttemptResultRead(AttemptSummaryRead):
    """Returned only after submission (includes server-graded answers and explanations)."""

    review: list[GradedQuestionReview]
    topic_breakdown: list[TopicPerformance]


class TheoryProgressRead(BaseModel):
    """Published theory progress summary for students, licensing eligibility and staff dashboards."""

    student_id: str
    total_attempts: int
    graded_attempts: int
    passed_attempts: int
    quizzes_completed: int
    practice_exams_completed: int
    mock_tests_completed: int
    average_score_pct: float
    best_score_pct: float
    latest_score_pct: float | None = None
    best_mock_test_score_pct: float | None = None
    mock_test_passed: bool
    ll_theory_ready: bool
    weak_topics: list[TopicPerformance]
    topic_performance: list[TopicPerformance]
    recent_attempts: list[AttemptSummaryRead]


class RecommendedResourceRead(BaseModel):
    """Study material matched to a student's weak theory topic (<70% accuracy)."""

    topic: str
    topic_accuracy_pct: float
    is_assigned: bool
    resource: ResourceRead


class RoadSignReferenceRead(BaseModel):
    """Verified road signs grouped by statutory Indian categories for printable study reference."""

    mandatory: list[ResourceRead] = Field(default_factory=list)
    cautionary: list[ResourceRead] = Field(default_factory=list)
    informatory: list[ResourceRead] = Field(default_factory=list)
    other: list[ResourceRead] = Field(default_factory=list)
    total: int = 0
