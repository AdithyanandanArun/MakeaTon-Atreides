"""Scheduling REST API: public availability, booking lifecycle, and timetable."""
from datetime import date, datetime, time, timedelta
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Query, Response, status
from pydantic import AwareDatetime
from sqlalchemy import select

from app.api.dependencies import OperationsUser, DatabaseSession
from app.modules.scheduling import special as special_api
from app.modules.scheduling import replay, service
from app.modules.scheduling.models import (
    Booking,
    BookingJourneyEvent,
    RecurringSchedule,
    SchedulingEvent,
    WaitlistEntry,
)
from app.modules.scheduling.schemas import (
    AvailabilitySlot,
    BookingJourneyEventRead,
    BookingJourneyUpdate,
    BookingReallocationBatch,
    BookingCreate,
    BookingRead,
    BookingReschedule,
    BookingStatusUpdate,
    OpenSession,
    SessionJoin,
    RecurringScheduleCreate,
    RecurringScheduleRead,
    SchedulingEventRead,
    SchedulingSettingsRead,
    SchedulingSettingsUpdate,
    TeachingTimeCorrection,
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
def get_settings(db: DatabaseSession, user: OperationsUser):
    from app.modules.scheduling.policy import get_policy
    return {**service.settings_for(db), "late_cancellation_minutes": get_policy(db).cancellation_minutes}


@router.put("/scheduling/settings", response_model=SchedulingSettingsRead)
def put_settings(
    request: SchedulingSettingsUpdate, db: DatabaseSession, user: OperationsUser
):
    _require_staff(user, manager=True)
    from app.modules.scheduling.policy import get_policy
    policy = get_policy(db)
    if "late_cancellation_minutes" in request.model_fields_set:
        policy.cancellation_minutes = request.late_cancellation_minutes
        db.add(policy)
    service.update_settings(db, request.model_copy(update={"late_cancellation_minutes": policy.cancellation_minutes}))
    _commit(db)
    return get_settings(db, user)


@router.get("/scheduling/recurring-schedules", response_model=list[RecurringScheduleRead])
def recurring_schedules(db: DatabaseSession, user: OperationsUser):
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
    request: RecurringScheduleCreate, db: DatabaseSession, user: OperationsUser
):
    _require_staff(user, manager=True)
    result = service.create_recurring_schedule(db, request)
    _commit(db)
    return result


@router.delete("/scheduling/recurring-schedules/{schedule_id}", status_code=204)
def delete_recurring_schedule(schedule_id: int, db: DatabaseSession, user: OperationsUser):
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
    user: OperationsUser,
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
    refresher: bool = False,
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
        refresher=refresher,
    )


@router.get("/scheduling/capacity")
def capacity(
    db: DatabaseSession,
    user: OperationsUser,
    category: Literal["two_wheeler", "four_wheeler"],
    kind: Literal["trial", "practical", "test"],
    start_at: AwareDatetime,
    end_at: AwareDatetime,
    refresher: bool = False,
):
    _require_staff(user)
    return service.capacity_report(
        db,
        category=category,
        kind=kind,
        range_start=start_at,
        range_end=end_at,
        refresher=refresher,
    )


@router.post(
    "/scheduling/bookings", response_model=BookingRead, status_code=status.HTTP_201_CREATED
)
def create_booking(request: BookingCreate, db: DatabaseSession, user: OperationsUser, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    claim, saved = replay.claim(db, user.id, idempotency_key, "create", request)
    if saved is not None:
        return saved
    booking = service.create_booking(db, user, request)
    view = service.booking_views(db, [booking])[0]
    replay.save(claim, view)
    _commit(db)
    return view


@router.get("/scheduling/sessions", response_model=list[OpenSession])
def open_sessions(
    db: DatabaseSession,
    user: OperationsUser,
    start_at: AwareDatetime,
    end_at: AwareDatetime,
    category: Literal["two_wheeler", "four_wheeler"] | None = None,
):
    if user.role not in ("student", "manager", "staff"):
        raise HTTPException(403, "This account cannot view open lessons.")
    if end_at <= start_at or end_at - start_at > timedelta(days=service.MAX_AVAILABILITY_DAYS):
        raise HTTPException(422, "A valid search window of at most 31 days is required.")
    return service.open_sessions(db, range_start=start_at, range_end=end_at, category=category)


@router.post(
    "/scheduling/sessions/{session_id}/join",
    response_model=BookingRead,
    status_code=status.HTTP_201_CREATED,
)
def join_session(session_id: int, request: SessionJoin, db: DatabaseSession, user: OperationsUser, idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")):
    claim, saved = replay.claim(db, user.id, idempotency_key, f"join:{session_id}", request)
    if saved is not None:
        return saved
    booking = service.join_session(db, user, session_id, request)
    view = service.booking_views(db, [booking])[0]
    replay.save(claim, view)
    _commit(db)
    return view


@router.get("/scheduling/bookings", response_model=list[BookingRead])
def bookings(
    db: DatabaseSession,
    user: OperationsUser,
    start_at: AwareDatetime | None = None,
    end_at: AwareDatetime | None = None,
    student_id: int | None = Query(default=None, gt=0),
    category: Literal["two_wheeler", "four_wheeler"] | None = None,
    kind: Literal["trial", "practical", "test", "maintenance"] | None = None,
    status_filter: Literal[
        "confirmed", "attended", "completed", "cancelled", "no_show"
    ]
    | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=200),
):
    return service.booking_views(
        db,
        service.list_bookings(
            db,
            user,
            start_at=start_at,
            end_at=end_at,
            status=status_filter,
            student_id=student_id,
            category=category,
            kind=kind,
            limit=limit,
        ),
    )


@router.get("/scheduling/bookings/{booking_id}", response_model=BookingRead)
def booking(booking_id: int, db: DatabaseSession, user: OperationsUser):
    return service.booking_views(db, [service.get_visible_booking(db, booking_id, user)])[0]


@router.get(
    "/scheduling/bookings/{booking_id}/alternatives",
    response_model=list[AvailabilitySlot],
)
def booking_alternatives(
    booking_id: int,
    db: DatabaseSession,
    user: OperationsUser,
    start_at: AwareDatetime,
    end_at: AwareDatetime,
):
    row = service.get_visible_booking(db, booking_id, user)
    if row.status != "confirmed" or row.kind == "maintenance":
        raise HTTPException(409, "Only confirmed lessons and tests can be rescheduled.")
    instructor_id = user.id if user.role == "instructor" else None
    return service.list_availability(
        db,
        omit_booking_id=row.id,
        category=row.category,
        kind=row.kind,
        range_start=start_at,
        range_end=end_at,
        student_id=row.student_id,
        instructor_id=instructor_id,
        preferred_instructor_id=row.instructor_id,
        route_id=row.route_id,
        pickup=row.pickup,
        dropoff=row.dropoff,
        refresher=service._is_refresher(row.category, row.start_at, row.end_at),
    )[:50]


@router.get(
    "/scheduling/bookings/{booking_id}/history",
    response_model=list[SchedulingEventRead],
)
def booking_history(booking_id: int, db: DatabaseSession, user: OperationsUser):
    service.get_visible_booking(db, booking_id, user)
    return db.scalars(
        select(SchedulingEvent)
        .where(SchedulingEvent.booking_id == booking_id)
        .order_by(SchedulingEvent.created_at, SchedulingEvent.id)
    ).all()


@router.post("/scheduling/bookings/{booking_id}/cancel", response_model=BookingRead)
def cancel_booking(booking_id: int, db: DatabaseSession, user: OperationsUser):
    row = service.get_visible_booking(db, booking_id, user, for_update=True)
    result = service.cancel_booking(db, row, user)
    _commit(db)
    return service.booking_views(db, [result])[0]


@router.patch("/scheduling/bookings/{booking_id}/reschedule", response_model=BookingRead)
def reschedule_booking(
    booking_id: int,
    request: BookingReschedule,
    db: DatabaseSession,
    user: OperationsUser,
):
    row = service.get_visible_booking(db, booking_id, user, for_update=True)
    result = service.reschedule_booking(db, row, user, request)
    _commit(db)
    return service.booking_views(db, [result])[0]


@router.patch("/scheduling/bookings/{booking_id}/status", response_model=BookingRead)
def update_booking_status(
    booking_id: int,
    request: BookingStatusUpdate,
    db: DatabaseSession,
    user: OperationsUser,
):
    row = service.get_visible_booking(db, booking_id, user, for_update=True)
    result = service.update_status(db, row, user, request)
    _commit(db)
    return service.booking_views(db, [result])[0]


@router.post(
    "/scheduling/bookings/{booking_id}/journey",
    response_model=BookingRead,
)
def update_journey(
    booking_id: int,
    request: BookingJourneyUpdate,
    db: DatabaseSession,
    user: OperationsUser,
):
    row = service.get_visible_booking(db, booking_id, user, for_update=True)
    result = service.record_journey_update(db, row, user, request)
    _commit(db)
    return service.booking_views(db, [result])[0]


@router.get(
    "/scheduling/bookings/{booking_id}/journey",
    response_model=list[BookingJourneyEventRead],
)
def booking_journey(
    booking_id: int, db: DatabaseSession, user: OperationsUser
):
    service.get_visible_booking(db, booking_id, user)
    return db.scalars(
        select(BookingJourneyEvent)
        .where(BookingJourneyEvent.booking_id == booking_id)
        .order_by(BookingJourneyEvent.created_at, BookingJourneyEvent.id)
    ).all()


@router.patch(
    "/scheduling/bookings/{booking_id}/teaching-times",
    response_model=BookingRead,
)
def correct_teaching_times(
    booking_id: int,
    request: TeachingTimeCorrection,
    db: DatabaseSession,
    user: OperationsUser,
):
    row = service.get_visible_booking(db, booking_id, user, for_update=True)
    result = service.correct_teaching_times(db, row, user, request)
    _commit(db)
    return service.booking_views(db, [result])[0]


@router.post(
    "/scheduling/reallocation",
    response_model=list[BookingRead],
)
def reallocate_bookings(
    request: BookingReallocationBatch,
    db: DatabaseSession,
    user: OperationsUser,
):
    result = service.reallocate_bookings(db, user, request)
    _commit(db)
    return service.booking_views(db, result)


@router.get("/scheduling/timetable", response_model=list[BookingRead])
def timetable(
    db: DatabaseSession,
    user: OperationsUser,
    date_on: date = Query(alias="date"),
    view: Literal["day", "week"] = "week",
    instructor_id: int | None = None,
):
    if user.role == "instructor":
        if instructor_id is not None and instructor_id != user.id:
            raise HTTPException(403, "Instructors can only view their own timetable.")
        instructor_id = user.id
    elif user.role not in ("manager", "staff"):
        raise HTTPException(403, "Only instructors and staff can view the timetable.")
    if instructor_id is None:
        raise HTTPException(422, "Choose an instructor to view the timetable.")
    zone = service._timezone(service.settings_for(db)["timezone_name"])
    first_day = date_on if view == "day" else date_on - timedelta(days=date_on.weekday())
    start_at = datetime.combine(first_day, time.min, tzinfo=zone)
    end_at = start_at + timedelta(days=1 if view == "day" else 7)
    rows = db.scalars(
        select(Booking)
        .where(
            Booking.instructor_id == instructor_id,
            Booking.start_at < end_at,
            Booking.end_at > start_at,
        )
        .order_by(Booking.start_at)
    ).all()
    return service.booking_views(db, rows)


@router.post(
    "/scheduling/waitlist", response_model=WaitlistRead, status_code=status.HTTP_201_CREATED
)
def join_waitlist(request: WaitlistCreate, db: DatabaseSession, user: OperationsUser):
    entry = service.create_waitlist_entry(db, user, request)
    _commit(db)
    return entry


@router.get("/scheduling/waitlist", response_model=list[WaitlistRead])
def waitlist(db: DatabaseSession, user: OperationsUser):
    return service.list_waitlist(db, user)


@router.post("/scheduling/waitlist/{entry_id}/accept", response_model=BookingRead)
def accept_waitlist(
    entry_id: int,
    request: WaitlistAccept,
    db: DatabaseSession,
    user: OperationsUser,
):
    entry = db.get(WaitlistEntry, entry_id, with_for_update=True)
    if entry is None:
        raise HTTPException(404, "Waitlist entry not found.")
    result = service.accept_waitlist_offer(db, entry, user, request.vehicle_id)
    _commit(db)
    return service.booking_views(db, [result])[0]


@router.post("/scheduling/waitlist/{entry_id}/cancel", response_model=WaitlistRead)
def leave_waitlist(entry_id: int, db: DatabaseSession, user: OperationsUser):
    entry = db.get(WaitlistEntry, entry_id, with_for_update=True)
    if entry is None:
        raise HTTPException(404, "Waitlist entry not found.")
    result = service.cancel_waitlist_entry(db, entry, user)
    _commit(db)
    return result


router.include_router(special_api.router)
