"""Scheduling REST API: public availability, booking lifecycle, and timetable."""
from datetime import date, datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import AwareDatetime
from sqlalchemy import select

from app.api.dependencies import CurrentUser, DatabaseSession
from app.modules.scheduling import service
from app.modules.scheduling.models import (
    Booking,
    RecurringSchedule,
    SchedulingEvent,
    WaitlistEntry,
)
from app.modules.scheduling.schemas import (
    AvailabilitySlot,
    BookingCreate,
    BookingRead,
    BookingReschedule,
    BookingStatusUpdate,
    RecurringScheduleCreate,
    RecurringScheduleRead,
    SchedulingEventRead,
    SchedulingSettingsRead,
    SchedulingSettingsUpdate,
    WaitlistAccept,
    WaitlistCreate,
    WaitlistRead,
)

router = APIRouter()


def _require_staff(user, *, manager: bool = False) -> None:
    roles = ("manager",) if manager else ("manager", "staff")
    if user.role not in roles:
        raise HTTPException(403, "Insufficient permissions.")


def _commit(db) -> None:
    service.commit_or_conflict(db)


@router.get("/scheduling/settings", response_model=SchedulingSettingsRead)
def get_settings(db: DatabaseSession, user: CurrentUser):
    return service.settings_for(db)


@router.put("/scheduling/settings", response_model=SchedulingSettingsRead)
def put_settings(
    request: SchedulingSettingsUpdate, db: DatabaseSession, user: CurrentUser
):
    _require_staff(user, manager=True)
    result = service.update_settings(db, request)
    _commit(db)
    return result


@router.get("/scheduling/recurring-schedules", response_model=list[RecurringScheduleRead])
def recurring_schedules(db: DatabaseSession, user: CurrentUser):
    return db.scalars(
        select(RecurringSchedule)
        .where(RecurringSchedule.active.is_(True))
        .order_by(RecurringSchedule.weekday, RecurringSchedule.start_time)
    ).all()


@router.post(
    "/scheduling/recurring-schedules",
    response_model=RecurringScheduleRead,
    status_code=status.HTTP_201_CREATED,
)
def add_recurring_schedule(
    request: RecurringScheduleCreate, db: DatabaseSession, user: CurrentUser
):
    _require_staff(user, manager=True)
    result = service.create_recurring_schedule(db, request)
    _commit(db)
    return result


@router.delete("/scheduling/recurring-schedules/{schedule_id}", status_code=204)
def delete_recurring_schedule(schedule_id: int, db: DatabaseSession, user: CurrentUser):
    _require_staff(user, manager=True)
    row = db.get(RecurringSchedule, schedule_id)
    if row is None:
        raise HTTPException(404, "Recurring schedule not found.")
    row.active = False
    _commit(db)
    return Response(status_code=204)


@router.get("/scheduling/availability", response_model=list[AvailabilitySlot])
def availability(
    db: DatabaseSession,
    user: CurrentUser,
    category: Literal["two_wheeler", "four_wheeler"],
    kind: Literal["trial", "practical", "test"],
    start_at: AwareDatetime,
    end_at: AwareDatetime,
    student_id: int | None = None,
    instructor_id: int | None = None,
    preferred_instructor_id: int | None = None,
    vehicle_id: int | None = None,
    route_id: int | None = None,
    pickup: str | None = Query(default=None, max_length=240),
    dropoff: str | None = Query(default=None, max_length=240),
):
    if user.role == "student":
        if student_id is not None and student_id != user.id:
            raise HTTPException(403, "Students can only check their own availability.")
        student_id = user.id
    elif user.role == "instructor":
        if instructor_id is not None and instructor_id != user.id:
            raise HTTPException(403, "Instructors can only check their own availability.")
        instructor_id = user.id
    elif user.role not in ("manager", "staff"):
        raise HTTPException(403, "This account cannot view scheduling availability.")
    return service.list_availability(
        db,
        category=category,
        kind=kind,
        range_start=start_at,
        range_end=end_at,
        student_id=student_id,
        instructor_id=instructor_id,
        preferred_instructor_id=preferred_instructor_id,
        vehicle_id=vehicle_id,
        route_id=route_id,
        pickup=pickup,
        dropoff=dropoff,
    )


