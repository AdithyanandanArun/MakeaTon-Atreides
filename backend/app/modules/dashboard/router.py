"""Expose six-stage journey tracker, lifecycle snapshot sync and student progress reports."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import CurrentUser, DatabaseSession
from app.core.security import (
    AuthenticatedUser,
    STAFF_ROLES,
    assert_student_self_or_staff,
    require_roles,
)
from app.modules.assessments.schemas import PracticalVehicleCategory
from app.modules.dashboard import service
from app.modules.dashboard.schemas import (
    JourneyProgressRead,
    LifecycleSnapshotRead,
    LifecycleSnapshotUpsert,
    StudentProgressReportRead,
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

StaffUser = Annotated[AuthenticatedUser, Depends(require_roles(*STAFF_ROLES))]


@router.put("/students/{student_id}/lifecycle", response_model=LifecycleSnapshotRead)
def sync_student_lifecycle_snapshot(
    student_id: str,
    payload: LifecycleSnapshotUpsert,
    db: DatabaseSession,
    _actor: StaffUser,
) -> LifecycleSnapshotRead:
    """Sync registration, documents, licensing, booking and credit state from owning modules."""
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
