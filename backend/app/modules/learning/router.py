"""Expose learning resources, PDF uploads, assignments and completion tracking endpoints."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from fastapi.responses import FileResponse

from app.api.contracts import Page
from app.api.dependencies import DatabaseSession
from app.api.learning import CurrentUser
from app.core.pagination import Pagination
from app.api.learning import (
    AuthenticatedUser,
    LEARNING_AUTHOR_ROLES,
    STAFF_ROLES,
    assert_student_self_or_staff,
    require_roles,
)
from app.modules.learning import exam_service, service
from app.modules.learning.schemas import (
    AssignmentCreate,
    AssignmentRead,
    AssignmentTargetType,
    AttemptResultRead,
    AttemptStartRead,
    AttemptSubmitRequest,
    AttemptSummaryRead,
    CompletionRead,
    CompletionStatus,
    CompletionUpdate,
    EnrolmentRead,
    EnrolmentStatus,
    EnrolmentSyncRequest,
    ExamCreate,
    ExamRead,
    ExamType,
    JourneyStage,
    LearningCompletionSummary,
    QuestionCreate,
    QuestionDifficulty,
    QuestionStaffRead,
    QuestionType,
    QuestionUpdate,
    RecommendedResourceRead,
    ResourceCreate,
    ResourceRead,
    ResourceType,
    ResourceUpdate,
    RoadSignReferenceRead,
    StudentAssignedResourceRead,
    TheoryProgressRead,
    VehicleCategory,
)

router = APIRouter(prefix="/learning", tags=["learning"])

AuthorUser = Annotated[AuthenticatedUser, Depends(require_roles(*LEARNING_AUTHOR_ROLES))]
StaffUser = Annotated[AuthenticatedUser, Depends(require_roles(*STAFF_ROLES))]


@router.post("/resources", response_model=ResourceRead, status_code=status.HTTP_201_CREATED)
def create_learning_resource(
    payload: ResourceCreate,
    db: DatabaseSession,
    actor: AuthorUser,
) -> ResourceRead:
    """Create a YouTube link, PDF placeholder, theory lesson, traffic rule or road sign."""
    return service.create_resource(db, payload, actor)


@router.get("/resources", response_model=Page[ResourceRead])
def list_learning_resources(
    db: DatabaseSession,
    actor: CurrentUser,
    pagination: Annotated[Pagination, Depends()],
    resource_type: ResourceType | None = Query(default=None),
    vehicle_category: VehicleCategory | None = Query(default=None),
    journey_stage: JourneyStage | None = Query(default=None),
    language: str | None = Query(default=None),
    topic: str | None = Query(default=None),
    search: str | None = Query(default=None),
    include_archived: bool = Query(default=False),
) -> Page[ResourceRead]:
    """List learning resources with pagination and filters."""
    return service.list_resources(
        db,
        actor,
        pagination,
        resource_type=resource_type,
        vehicle_category=vehicle_category,
        journey_stage=journey_stage,
        language=language,
        topic=topic,
        search=search,
        include_archived=include_archived,
    )


@router.get("/road-signs", response_model=RoadSignReferenceRead)
def get_road_sign_reference(
    db: DatabaseSession,
    _actor: CurrentUser,
    language: str | None = Query(default=None),
    search: str | None = Query(default=None),
) -> RoadSignReferenceRead:
    """Return published, verified road-sign reference entries grouped by statutory category."""
    return service.list_road_sign_reference(db, language=language, search=search)


@router.get("/resources/{resource_id}", response_model=ResourceRead)
def get_learning_resource(
    resource_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
) -> ResourceRead:
    """Fetch one learning resource."""
    return service.get_resource(db, resource_id, actor)


@router.patch("/resources/{resource_id}", response_model=ResourceRead)
def update_learning_resource(
    resource_id: str,
    payload: ResourceUpdate,
    db: DatabaseSession,
    _actor: AuthorUser,
) -> ResourceRead:
    """Update resource metadata or content."""
    return service.update_resource(db, resource_id, payload)


@router.delete("/resources/{resource_id}", response_model=ResourceRead)
def archive_learning_resource(
    resource_id: str,
    db: DatabaseSession,
    _actor: AuthorUser,
) -> ResourceRead:
    """Soft-archive a learning resource so historical completion data remains intact."""
    return service.archive_resource(db, resource_id)


@router.post("/resources/{resource_id}/pdf", response_model=ResourceRead)
async def upload_learning_resource_pdf(
    resource_id: str,
    db: DatabaseSession,
    _actor: AuthorUser,
    file: UploadFile = File(...),
) -> ResourceRead:
    """Upload and validate a private PDF document for a learning resource."""
    data = await file.read()
    return service.attach_resource_pdf(
        db,
        resource_id,
        filename=file.filename,
        content_type=file.content_type,
        file_bytes=data,
    )


@router.get("/resources/{resource_id}/pdf")
def download_learning_resource_pdf(
    resource_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
) -> FileResponse:
    """Stream the private PDF attached to a learning resource."""
    path, filename, content_type = service.get_resource_pdf_file(db, resource_id, actor)
    return FileResponse(path=path, media_type=content_type, filename=filename)


@router.post("/enrolments", response_model=EnrolmentRead, status_code=status.HTTP_201_CREATED)
def sync_student_course_enrolment(
    payload: EnrolmentSyncRequest,
    db: DatabaseSession,
    _actor: AuthorUser,
) -> EnrolmentRead:
    """Register or update a student's course enrolment so course assignments apply automatically."""
    return service.sync_enrolment(db, payload)


@router.get("/enrolments", response_model=list[EnrolmentRead])
def list_student_course_enrolments(
    db: DatabaseSession,
    actor: CurrentUser,
    student_id: str | None = Query(default=None),
    course_id: str | None = Query(default=None),
    status_filter: EnrolmentStatus | None = Query(default=None, alias="status"),
) -> list[EnrolmentRead]:
    """List student course enrolments (students may only query their own)."""
    if actor.role not in STAFF_ROLES:
        effective_id = actor.effective_student_id or actor.user_id
        if student_id and student_id != effective_id:
            assert_student_self_or_staff(actor, student_id)
        student_id = effective_id
    return service.list_enrolments(
        db, student_id=student_id, course_id=course_id, status_filter=status_filter
    )


@router.post("/assignments", response_model=AssignmentRead, status_code=status.HTTP_201_CREATED)
def create_resource_assignment(
    payload: AssignmentCreate,
    db: DatabaseSession,
    actor: AuthorUser,
) -> AssignmentRead:
    """Assign a learning resource directly to a student or to an entire course."""
    return service.create_assignment(db, payload, actor)


@router.get("/assignments", response_model=Page[AssignmentRead])
def list_resource_assignments(
    db: DatabaseSession,
    _actor: StaffUser,
    pagination: Annotated[Pagination, Depends()],
    resource_id: str | None = Query(default=None),
    target_type: AssignmentTargetType | None = Query(default=None),
    student_id: str | None = Query(default=None),
    course_id: str | None = Query(default=None),
) -> Page[AssignmentRead]:
    """List resource assignments for staff management."""
    return service.list_assignments(
        db,
        pagination,
        resource_id=resource_id,
        target_type=target_type,
        student_id=student_id,
        course_id=course_id,
    )


@router.delete("/assignments/{assignment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resource_assignment(
    assignment_id: str,
    db: DatabaseSession,
    _actor: AuthorUser,
) -> Response:
    """Remove a resource assignment."""
    service.delete_assignment(db, assignment_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/students/{student_id}/resources", response_model=Page[StudentAssignedResourceRead])
def list_student_assigned_resources(
    student_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    pagination: Annotated[Pagination, Depends()],
    resource_type: ResourceType | None = Query(default=None),
    vehicle_category: VehicleCategory | None = Query(default=None),
    journey_stage: JourneyStage | None = Query(default=None),
    topic: str | None = Query(default=None),
    language: str | None = Query(default=None),
    completion_status: CompletionStatus | None = Query(default=None),
    course_ids: list[str] | None = Query(default=None),
) -> Page[StudentAssignedResourceRead]:
    """Return a deduplicated feed of resources assigned directly or via enrolled courses."""
    assert_student_self_or_staff(actor, student_id)
    return service.list_student_assigned_resources(
        db,
        student_id,
        pagination,
        resource_type=resource_type,
        vehicle_category=vehicle_category,
        journey_stage=journey_stage,
        topic=topic,
        language=language,
        completion_status=completion_status,
        extra_course_ids=course_ids,
    )


@router.get(
    "/students/{student_id}/recommended-resources",
    response_model=list[RecommendedResourceRead],
)
def get_student_recommended_resources(
    student_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    limit: int = Query(default=12, ge=1, le=50),
) -> list[RecommendedResourceRead]:
    """Return published, non-archived study resources matching a student's weak theory topics (<70%)."""
    assert_student_self_or_staff(actor, student_id)
    return service.get_weak_topic_recommendations(db, student_id, limit=limit)


@router.get("/students/{student_id}/summary", response_model=LearningCompletionSummary)
def get_student_learning_summary(
    student_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    course_ids: list[str] | None = Query(default=None),
) -> LearningCompletionSummary:
    """Summarize assigned resource completion progress for dashboards and journey tracking."""
    assert_student_self_or_staff(actor, student_id)
    return service.get_student_learning_summary(db, student_id, extra_course_ids=course_ids)


@router.put("/students/{student_id}/completions/{resource_id}", response_model=CompletionRead)
def update_student_resource_completion(
    student_id: str,
    resource_id: str,
    payload: CompletionUpdate,
    db: DatabaseSession,
    actor: CurrentUser,
) -> CompletionRead:
    """Record or update one canonical completion status per (student, resource)."""
    assert_student_self_or_staff(actor, student_id)
    return service.upsert_completion(
        db,
        student_id=student_id,
        resource_id=resource_id,
        payload=payload,
        actor=actor,
    )


# --- Issue #22: Question bank, quizzes, practice exams and LL mock tests ---


@router.post("/questions", response_model=QuestionStaffRead, status_code=status.HTTP_201_CREATED)
def create_question(
    payload: QuestionCreate,
    db: DatabaseSession,
    actor: AuthorUser,
) -> QuestionStaffRead:
    """Add an MCQ or road-sign question with server-side answer key and explanation."""
    return exam_service.create_question(db, payload, actor)


@router.get("/questions", response_model=Page[QuestionStaffRead])
def list_questions(
    db: DatabaseSession,
    _actor: StaffUser,
    pagination: Annotated[Pagination, Depends()],
    question_type: QuestionType | None = Query(default=None),
    topic: str | None = Query(default=None),
    vehicle_category: VehicleCategory | None = Query(default=None),
    difficulty: QuestionDifficulty | None = Query(default=None),
    include_inactive: bool = Query(default=False),
) -> Page[QuestionStaffRead]:
    """List question bank items for staff (students never receive answer keys directly)."""
    return exam_service.list_questions(
        db,
        pagination,
        question_type=question_type,
        topic=topic,
        vehicle_category=vehicle_category,
        difficulty=difficulty,
        include_inactive=include_inactive,
    )


@router.patch("/questions/{question_id}", response_model=QuestionStaffRead)
def update_question(
    question_id: str,
    payload: QuestionUpdate,
    db: DatabaseSession,
    _actor: AuthorUser,
) -> QuestionStaffRead:
    """Update a question bank entry."""
    return exam_service.update_question(db, question_id, payload)


@router.post("/exams", response_model=ExamRead, status_code=status.HTTP_201_CREATED)
def create_exam(
    payload: ExamCreate,
    db: DatabaseSession,
    actor: AuthorUser,
) -> ExamRead:
    """Create a timed road-sign quiz, practice exam or learner's licence mock test."""
    return exam_service.create_exam(db, payload, actor)


@router.get("/exams", response_model=Page[ExamRead])
def list_exams(
    db: DatabaseSession,
    actor: CurrentUser,
    pagination: Annotated[Pagination, Depends()],
    exam_type: ExamType | None = Query(default=None),
    vehicle_category: VehicleCategory | None = Query(default=None),
    include_archived: bool = Query(default=False),
) -> Page[ExamRead]:
    """List available quizzes, practice exams and mock tests."""
    return exam_service.list_exams(
        db,
        actor,
        pagination,
        exam_type=exam_type,
        vehicle_category=vehicle_category,
        include_archived=include_archived,
    )


@router.get("/exams/{exam_id}", response_model=ExamRead)
def get_exam(
    exam_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
) -> ExamRead:
    """Fetch metadata for one quiz, practice exam or mock test."""
    return exam_service.get_exam(db, exam_id, actor)


@router.post(
    "/exams/{exam_id}/attempts",
    response_model=AttemptStartRead,
    status_code=status.HTTP_201_CREATED,
)
def start_exam_attempt(
    exam_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    student_id: str | None = Query(default=None),
) -> AttemptStartRead:
    """Start a timed attempt and return sanitized question prompts without answer keys."""
    target_student = student_id or actor.effective_student_id or actor.user_id
    assert_student_self_or_staff(actor, target_student)
    return exam_service.start_exam_attempt(db, exam_id, target_student, actor)


@router.post("/attempts/{attempt_id}/submit", response_model=AttemptResultRead)
def submit_exam_attempt(
    attempt_id: str,
    payload: AttemptSubmitRequest,
    db: DatabaseSession,
    actor: CurrentUser,
) -> AttemptResultRead:
    """Grade an attempt on the server, persist scores and return explanations."""
    return exam_service.submit_exam_attempt(db, attempt_id, payload, actor)


@router.get("/attempts/{attempt_id}", response_model=AttemptStartRead | AttemptResultRead)
def get_exam_attempt(
    attempt_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
) -> AttemptStartRead | AttemptResultRead:
    """Inspect an attempt (omits answer keys while in progress; shows full review once graded)."""
    return exam_service.get_attempt_detail(db, attempt_id, actor)


@router.get("/students/{student_id}/attempts", response_model=Page[AttemptSummaryRead])
def list_student_exam_attempts(
    student_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    pagination: Annotated[Pagination, Depends()],
    exam_type: ExamType | None = Query(default=None),
) -> Page[AttemptSummaryRead]:
    """List a student's historical quiz, practice exam and mock test attempts."""
    assert_student_self_or_staff(actor, student_id)
    return exam_service.list_student_attempts(db, student_id, pagination, exam_type=exam_type)


@router.get("/students/{student_id}/theory-progress", response_model=TheoryProgressRead)
def get_student_theory_progress(
    student_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
) -> TheoryProgressRead:
    """Publish weak topics, attempt scores and LL theory readiness for students, licensing and staff."""
    assert_student_self_or_staff(actor, student_id)
    return exam_service.get_student_theory_progress(db, student_id)
