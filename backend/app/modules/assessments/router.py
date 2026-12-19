"""Expose 2W/4W rubrics, per-lesson assessments, cross-instructor handover history, mastery and readiness."""
from __future__ import annotations

from typing import Annotated

from sqlalchemy import select
from app.modules.families.service import active_link
from app.modules.assessments.models import CoachingHandoff
from app.modules.assessments.schemas import HandoffCreate, HandoffRead

from fastapi import APIRouter, Depends, HTTPException, Query, status
from app.modules.scheduling.models import Booking

from app.api.contracts import Page
from app.api.dependencies import DatabaseSession
from app.api.learning import CurrentUser
from app.core.pagination import Pagination
from app.api.learning import (
    AuthenticatedUser,
    UserRole,
    assert_student_self_or_staff,
    require_roles,
)
from app.modules.assessments import service
from app.modules.assessments.models import LessonAssessment
from app.modules.audit.service import record_change
from app.modules.assessments.schemas import (
    DrivingReadinessSummary,
    LessonAssessmentCreate,
    LessonAssessmentRead,
    LessonFeedbackUpdate,
    PracticalMasterySummary,
    PracticalVehicleCategory,
    ReadinessDecisionCreate,
    ReadinessDecisionRead,
    SkillRubricCreate,
    SkillRubricRead,
)

router = APIRouter(prefix="/assessments", tags=["assessments"])

AssessorUser = Annotated[
    AuthenticatedUser,
    Depends(require_roles(UserRole.INSTRUCTOR, UserRole.MANAGER, UserRole.ADMIN)),
]
RubricAdminUser = Annotated[
    AuthenticatedUser,
    Depends(require_roles(UserRole.MANAGER, UserRole.TECHNICAL_STAFF, UserRole.ADMIN)),
]


@router.get("/rubrics", response_model=list[SkillRubricRead])
def list_skill_rubrics(
    db: DatabaseSession,
    _actor: CurrentUser,
    vehicle_category: PracticalVehicleCategory | None = Query(default=None),
    include_inactive: bool = Query(default=False),
) -> list[SkillRubricRead]:
    """List standard and custom 2W/4W practical driving skill rubrics."""
    return service.list_rubrics(
        db, vehicle_category=vehicle_category, include_inactive=include_inactive
    )


@router.post("/rubrics", response_model=SkillRubricRead, status_code=status.HTTP_201_CREATED)
def create_skill_rubric(
    payload: SkillRubricCreate,
    db: DatabaseSession,
    _actor: RubricAdminUser,
) -> SkillRubricRead:
    """Add a new skill item to the two-wheeler or four-wheeler rubric."""
    return service.create_rubric_item(db, payload)


@router.post("/lessons", response_model=LessonAssessmentRead, status_code=status.HTTP_201_CREATED)
def create_lesson_assessment(
    payload: LessonAssessmentCreate,
    db: DatabaseSession,
    actor: AssessorUser,
) -> LessonAssessmentRead:
    """Persist a practical skill assessment against a completed lesson from scheduling."""
    assert_student_self_or_staff(actor, payload.student_id)
    if payload.student_id.isdecimal():
        key = payload.lesson_id
        booking = db.get(Booking, int(key)) if key.isdecimal() and len(key) <= 10 else None
        if (not booking or str(booking.id) != key or str(booking.student_id) != payload.student_id
                or booking.status != "completed" or booking.kind != "practical"
                or booking.category != payload.vehicle_category
                or (actor.role == UserRole.INSTRUCTOR and str(booking.instructor_id) != actor.user_id)):
            raise HTTPException(409, "Choose a completed practical booking for this student and instructor.")
        payload.lesson_date = booking.start_at
        suggested = service.coaching_progress(db, payload.student_id, payload.vehicle_category)["objective"]
        submitted = (payload.suggested_objective or "").strip()
        if payload.suggested_objective is not None and submitted != suggested:
            raise HTTPException(409, "The suggested objective has changed. Reload the coaching progress and review your draft.")
        if suggested and payload.objectives.strip() != suggested and len((payload.override_reason or "").strip()) < 3:
            raise HTTPException(422, "Explain why the suggested objective was changed.")
        payload.suggested_objective = suggested or None
    return service.create_lesson_assessment(db, payload, actor)


@router.patch("/lessons/{assessment_id}/feedback", response_model=LessonAssessmentRead)
def revise_lesson_feedback(
    assessment_id: str, payload: LessonFeedbackUpdate, db: DatabaseSession, actor: AssessorUser,
):
    assessment = db.get(LessonAssessment, assessment_id, with_for_update=True)
    if assessment is None:
        raise HTTPException(404, "Lesson assessment not found.")
    assert_student_self_or_staff(actor, assessment.student_id)
    if actor.role == UserRole.INSTRUCTOR and assessment.instructor_id != actor.user_id:
        raise HTTPException(403, "You can only revise feedback you recorded.")
    feedback = payload.feedback.strip()
    if len(feedback) < 3:
        raise HTTPException(422, "Enter at least three characters of feedback.")
    assessment.feedback = feedback
    assessment.next_lesson_focus = payload.next_lesson_focus.strip()
    record_change(db, db.info.get("actor_id"), "assessment.feedback_updated", "lesson_assessment", assessment.id)
    db.commit()
    return service.read_assessment(assessment)


@router.get("/students/{student_id}/lessons", response_model=Page[LessonAssessmentRead])
def list_student_lesson_assessments(
    student_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    pagination: Annotated[Pagination, Depends()],
    vehicle_category: PracticalVehicleCategory | None = Query(default=None),
) -> Page[LessonAssessmentRead]:
    """List prior lesson assessments across all instructors for handover and student review."""
    assert_student_self_or_staff(actor, student_id)
    return service.list_student_assessments(
        db, student_id, pagination, vehicle_category=vehicle_category
    )


@router.get("/students/{student_id}/mastery", response_model=PracticalMasterySummary)
def get_student_practical_mastery(
    student_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    vehicle_category: PracticalVehicleCategory = Query(default=PracticalVehicleCategory.FOUR_WHEELER),
) -> PracticalMasterySummary:
    """Compute weighted practical skill mastery and recurring weaknesses separately from readiness."""
    assert_student_self_or_staff(actor, student_id)
    return service.get_student_mastery(db, student_id, vehicle_category)


@router.get("/students/{student_id}/coaching-progress")
def get_coaching_progress(student_id: str, db: DatabaseSession, actor: CurrentUser,
                          vehicle_category: PracticalVehicleCategory = Query(default=PracticalVehicleCategory.FOUR_WHEELER)):
    assert_student_self_or_staff(actor, student_id)
    return service.coaching_progress(db, student_id, vehicle_category)


@router.post(
    "/students/{student_id}/readiness",
    response_model=ReadinessDecisionRead,
    status_code=status.HTTP_201_CREATED,
)
def record_driving_readiness(
    student_id: str,
    payload: ReadinessDecisionCreate,
    db: DatabaseSession,
    actor: AssessorUser,
) -> ReadinessDecisionRead:
    """Record an explicit driving-test readiness decision (ready, in_review, deferred, not_ready)."""
    assert_student_self_or_staff(actor, student_id)
    return service.record_readiness_decision(db, student_id, payload, actor)


@router.get("/students/{student_id}/readiness", response_model=DrivingReadinessSummary)
def get_student_driving_readiness(
    student_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    vehicle_category: PracticalVehicleCategory = Query(default=PracticalVehicleCategory.FOUR_WHEELER),
) -> DrivingReadinessSummary:
    """Expose driving-test readiness recommendation for students, licensing and operations."""
    assert_student_self_or_staff(actor, student_id)
    return service.get_student_readiness(db, student_id, vehicle_category)


@router.post("/lessons/{assessment_id}/handoffs", response_model=HandoffRead, status_code=201)
def add_handoff(assessment_id: str, payload: HandoffCreate, db: DatabaseSession, actor: AssessorUser):
    assessment = db.get(LessonAssessment, assessment_id)
    if assessment is None:
        raise HTTPException(404, "Assessment not found.")
    assert_student_self_or_staff(actor, assessment.student_id)
    if actor.role == UserRole.INSTRUCTOR and assessment.instructor_id != actor.user_id:
        raise HTTPException(403, "Only the instructor who recorded this assessment can add a handoff.")
    handoff = CoachingHandoff(assessment_id=assessment.id, student_id=assessment.student_id,
                               instructor_id=actor.user_id, note=payload.note)
    db.add(handoff)
    db.commit()
    db.refresh(handoff)
    return handoff


@router.get("/students/{student_id}/handoffs", response_model=list[HandoffRead])
def list_handoffs(student_id: str, db: DatabaseSession, actor: AssessorUser):
    assert_student_self_or_staff(actor, student_id)
    return db.scalars(select(CoachingHandoff).where(CoachingHandoff.student_id == student_id)
                      .order_by(CoachingHandoff.created_at.desc(), CoachingHandoff.id.desc()).limit(100)).all()


@router.get("/parent/children/{student_id}/progress")
def parent_progress(student_id: int, db: DatabaseSession, actor: CurrentUser,
                    vehicle_category: PracticalVehicleCategory = Query(default=PracticalVehicleCategory.FOUR_WHEELER)):
    # Check authorization on every request, including after a link is revoked.
    if (actor.role != UserRole.PARENT or not actor.user_id.isdecimal()
            or active_link(db, int(actor.user_id), student_id) is None):
        raise HTTPException(404, "Learner not found.")
    mastery = service.get_student_mastery(db, str(student_id), vehicle_category)
    readiness = service.get_student_readiness(db, str(student_id), vehicle_category)
    return {"vehicle_category": vehicle_category, "assessed_lessons_count": mastery.assessed_lessons_count,
            "overall_mastery_pct": mastery.overall_mastery_pct,
            "skills": [{"name": s.rubric_name, "latest_score": s.latest_score, "trend": s.trend}
                       for s in mastery.skills],
            "readiness_status": readiness.readiness_status,
            "timeline": service.coaching_progress(db, str(student_id), vehicle_category)["timeline"]}
