"""Expose six-stage journey tracker, lifecycle snapshot sync and student progress reports."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import DatabaseSession
from app.api.learning import CurrentUser
from app.api.learning import (
    AuthenticatedUser,
    UserRole,
    assert_student_self_or_staff,
    require_roles,
)
from app.modules.assessments.schemas import PracticalVehicleCategory
from app.modules.dashboard import service
from app.modules.dashboard.schemas import (
    InstructorDashboardRead,
    InstructorHandoverRead,
    JourneyProgressRead,
    LifecycleSnapshotRead,
    LifecycleSnapshotUpsert,
    StudentDashboardRead,
    StudentProgressReportRead,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

StaffUser = Annotated[AuthenticatedUser, Depends(require_roles(UserRole.MANAGER, UserRole.TECHNICAL_STAFF, UserRole.ADMIN))]
InstructorOrManagerUser = Annotated[
    AuthenticatedUser,
    Depends(require_roles(UserRole.INSTRUCTOR, UserRole.MANAGER, UserRole.ADMIN)),
]


@router.put("/students/{student_id}/lifecycle", response_model=LifecycleSnapshotRead)
def sync_student_lifecycle_snapshot(
    student_id: str,
    payload: LifecycleSnapshotUpsert,
    db: DatabaseSession,
    _actor: StaffUser,
) -> LifecycleSnapshotRead:
    """Sync registration, documents, licensing, booking and credit state from owning modules."""
    if student_id.isdecimal():
        raise HTTPException(409, "Local student dashboards are computed from live records.")
    return service.upsert_lifecycle_snapshot(db, student_id, payload)


@router.get("/students/{student_id}/journey", response_model=JourneyProgressRead)
def get_student_journey_progress(
    student_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    vehicle_category: PracticalVehicleCategory | None = Query(default=None),
) -> JourneyProgressRead:
    """Return the reusable six-stage student journey tracker and pending actions."""
    assert_student_self_or_staff(actor, student_id)
    return service.build_journey_progress(db, student_id, vehicle_category=vehicle_category)


@router.get("/students/{student_id}/progress-report", response_model=StudentProgressReportRead)
def get_student_progress_report(
    student_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    vehicle_category: PracticalVehicleCategory | None = Query(default=None),
) -> StudentProgressReportRead:
    """Return a full progress report with 6-stage journey, charts, lesson counts, history and readiness."""
    assert_student_self_or_staff(actor, student_id)
    return service.build_student_progress_report(db, student_id, vehicle_category=vehicle_category)


@router.get("/student", response_model=StudentDashboardRead)
def get_my_student_dashboard(
    db: DatabaseSession,
    actor: CurrentUser,
    vehicle_category: PracticalVehicleCategory | None = Query(default=None),
) -> StudentDashboardRead:
    """Return the authenticated student's own unified dashboard (strictly self-scoped)."""
    if actor.role != UserRole.STUDENT or not actor.effective_student_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only student accounts may access /dashboard/student; staff should use /students/{id}/summary.",
        )
    return service.build_student_dashboard(
        db, actor.effective_student_id, vehicle_category=vehicle_category
    )


@router.get("/students/{student_id}/summary", response_model=StudentDashboardRead)
def get_student_dashboard_summary(
    student_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    vehicle_category: PracticalVehicleCategory | None = Query(default=None),
) -> StudentDashboardRead:
    """Return the unified student dashboard for the student themselves or authorized staff."""
    assert_student_self_or_staff(actor, student_id)
    return service.build_student_dashboard(db, student_id, vehicle_category=vehicle_category)


@router.get("/instructor", response_model=InstructorDashboardRead)
def get_my_instructor_dashboard(
    db: DatabaseSession,
    actor: InstructorOrManagerUser,
) -> InstructorDashboardRead:
    """Return assigned students, handover counts and timetable action links for the signed-in instructor."""
    return service.build_instructor_dashboard(
        db, actor.user_id, instructor_name=actor.full_name or actor.user_id
    )


@router.get("/instructors/{instructor_id}", response_model=InstructorDashboardRead)
def get_instructor_dashboard_by_id(
    instructor_id: str,
    db: DatabaseSession,
    actor: InstructorOrManagerUser,
) -> InstructorDashboardRead:
    """Return an instructor's learning dashboard (instructors may only view their own roster)."""
    if actor.role == UserRole.INSTRUCTOR and actor.user_id != instructor_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Instructors may only view their own dashboard.",
        )
    return service.build_instructor_dashboard(db, instructor_id)


@router.get(
    "/instructor/students/{student_id}/handover",
    response_model=InstructorHandoverRead,
)
def get_instructor_student_handover(
    student_id: str,
    db: DatabaseSession,
    actor: InstructorOrManagerUser,
    vehicle_category: PracticalVehicleCategory | None = Query(default=None),
) -> InstructorHandoverRead:
    """Return cross-instructor handover feedback, weaknesses, history and workflow links for a student."""
    return service.build_instructor_student_handover(
        db, student_id, actor, vehicle_category=vehicle_category
    )


@router.get("/students/{student_id}/timeline")
def get_student_timeline(
    student_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    vehicle_category: PracticalVehicleCategory | None = Query(default=None),
):
    """Return seven milestones and the next confirmed appointment."""
    from app.modules.dashboard.timeline import build_timeline

    assert_student_self_or_staff(actor, student_id)
    return build_timeline(db, student_id, vehicle_category.value if vehicle_category else None)
