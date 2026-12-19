"""Scheduling rules and transactional booking operations.

Services flush but never commit. API handlers own the request transaction and
commit after a complete operation; PostgreSQL exclusion constraints close the
race left by availability pre-checks.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.identity.models import Account
from app.modules.scheduling.models import (
    Booking,
    RecurringSchedule,
    SchedulingEvent,
    SchedulingSettings,
    WaitlistEntry,
)
from app.modules.scheduling.schemas import (
    AvailabilitySlot,
    BookingCreate,
    BookingRead,
    BookingStatusUpdate,
    BookingReschedule,
    SchedulingSettingsUpdate,
    WaitlistCreate,
)
from app.modules.students.models import Student

ACTIVE_STATUSES = ("confirmed", "attended")
TERMINAL_STATUSES = ("completed", "cancelled", "no_show")
MAX_AVAILABILITY_DAYS = 31
MAX_AVAILABILITY_RESULTS = 1000

DEFAULT_SETTINGS = {
    "timezone_name": "Asia/Kolkata",
    "trial_duration_minutes": 60,
    "practical_duration_minutes": 60,
    "test_duration_minutes": 60,
    "slot_step_minutes": 30,
    "booking_horizon_days": 90,
    "minimum_notice_minutes": 60,
    "cancellation_notice_hours": 24,
    "max_trial_bookings": 1,
}


def settings_for(db: Session) -> dict:
    row = db.get(SchedulingSettings, 1)
    values = {name: getattr(row, name) for name in DEFAULT_SETTINGS} if row else {}
    return {**DEFAULT_SETTINGS, **values}


def duration_for(db: Session, kind: str) -> int:
    settings = settings_for(db)
    key = {
        "trial": "trial_duration_minutes",
        "practical": "practical_duration_minutes",
        "test": "test_duration_minutes",
    }.get(kind)
    if key is None:
        raise HTTPException(
            422, "This booking kind cannot be created through scheduling."
        )
    return int(settings[key])


def _timezone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(422, "Unknown scheduling timezone.") from exc


def _event(
    db: Session, event_type: str, booking: Booking | None = None, **payload
) -> None:
    db.add(
        SchedulingEvent(
            booking_id=booking.id if booking else None,
            student_id=booking.student_id
            if booking
            else payload.pop("student_id", None),
            event_type=event_type,
            payload=payload,
        )
    )


def _external_models():
    # Modules are independently owned. Import lazily so the scheduling API can
    # be mounted while a consuming module is still being assembled.
    from app.modules.fleet.models import Vehicle
    from app.modules.instructors.models import Instructor

    return Vehicle, Instructor


def _route_service():
    from app.modules.routes.service import validate_route

    return validate_route


def _credit_service():
    from app.modules.billing.service import reserve_credit, settle_credit

    return reserve_credit, settle_credit


def _booking_conflict(
    db: Session,
    *,
    start_at: datetime,
    end_at: datetime,
    student_id: int | None = None,
    instructor_id: int | None = None,
    vehicle_id: int | None = None,
    omit_booking_id: int | None = None,
) -> bool:
    clauses = [
        Booking.status.in_(ACTIVE_STATUSES),
        Booking.start_at < end_at,
        Booking.end_at > start_at,
    ]
    resources = []
    if student_id is not None:
        resources.append(Booking.student_id == student_id)
    if instructor_id is not None:
        resources.append(Booking.instructor_id == instructor_id)
    if vehicle_id is not None:
        resources.append(Booking.vehicle_id == vehicle_id)
    if not resources:
        return False
    clauses.append(or_(*resources))
    if omit_booking_id is not None:
        clauses.append(Booking.id != omit_booking_id)
    return db.scalar(select(Booking.id).where(*clauses).limit(1)) is not None


def _validate_window(
    start_at: datetime, end_at: datetime, kind: str, db: Session, category: str
) -> None:
    if start_at.tzinfo is None or end_at.tzinfo is None:
        raise HTTPException(422, "Booking times must include a timezone.")
    if end_at <= start_at:
        raise HTTPException(422, "end_at must be after start_at.")
    if end_at - start_at != timedelta(minutes=duration_for(db, kind)):
        raise HTTPException(
            422, "The booking duration does not match scheduling settings."
        )
    settings = settings_for(db)
    now = datetime.now(UTC)
    if start_at.astimezone(UTC) < now + timedelta(
        minutes=settings["minimum_notice_minutes"]
    ):
        raise HTTPException(422, "Choose a time with more advance notice.")
    if start_at.astimezone(UTC) > now + timedelta(
        days=settings["booking_horizon_days"]
    ):
        raise HTTPException(422, "The requested time is beyond the booking horizon.")

    zone = _timezone(settings["timezone_name"])
    start, end = start_at.astimezone(zone), end_at.astimezone(zone)
    schedules = db.scalars(
        select(RecurringSchedule).where(RecurringSchedule.active)
    ).all()
    windows = (
        [
            (r.start_time, r.end_time)
            for r in schedules
            if r.weekday == start.weekday() and r.category in (None, category)
        ]
        if schedules
        else [(time(8), time(18))]
    )
    if start.date() != end.date() or not any(
        opens <= start.time() < end.time() <= closes
        and (start - datetime.combine(start.date(), opens, tzinfo=zone))
        % timedelta(minutes=settings["slot_step_minutes"])
        == timedelta()
        for opens, closes in windows
    ):
        raise HTTPException(409, "Choose an available time in the school schedule.")


def _validate_student(
    db: Session,
    student_id: int,
    kind: str,
    *,
    lock: bool = False,
    omit_booking_id: int | None = None,
) -> Student:
    query = select(Student).where(Student.id == student_id)
    if lock:
        query = query.with_for_update()
    student = db.scalar(query)
    if student is None:
        raise HTTPException(404, "Student not found.")
    if kind == "practical" and not student.practical_eligible:
        raise HTTPException(
            403, "A verified learner licence is required for practical lessons."
        )
    if kind == "trial":
        max_trials = settings_for(db)["max_trial_bookings"]
        used_count = (
            db.scalar(
                select(func.count(Booking.id)).where(
                    Booking.student_id == student_id,
                    Booking.kind == "trial",
                    Booking.id != omit_booking_id,
                    Booking.status != "cancelled",
                )
            )
            or 0
        )
        if used_count >= max_trials:
            raise HTTPException(409, "The student's trial allowance has been used.")
    return student


def _validate_resources(
    db: Session,
    *,
    kind: str,
    category: str,
    student_id: int | None,
    instructor_id: int | None,
    vehicle_id: int | None,
    route_id: int | None,
    pickup: str | None,
    dropoff: str | None,
    start_at: datetime,
    end_at: datetime,
    omit_booking_id: int | None = None,
) -> tuple[int, int | None]:
    Vehicle, _Instructor = _external_models()
    if student_id is not None:
        _validate_student(
            db, student_id, kind, lock=True, omit_booking_id=omit_booking_id
        )
        if _booking_conflict(
            db,
            student_id=student_id,
            start_at=start_at,
            end_at=end_at,
            omit_booking_id=omit_booking_id,
        ):
            raise HTTPException(
                409, "The student already has a booking during this time."
            )

    if kind in ("trial", "practical") and instructor_id is None:
        raise HTTPException(422, "Choose an instructor for a lesson.")
    if instructor_id is not None:
        from app.modules.instructors.service import eligible

        if not eligible(db, instructor_id, category, start_at, end_at):
            raise HTTPException(
                409, "The instructor is unavailable for this category and time."
            )
        if _booking_conflict(
            db,
            instructor_id=instructor_id,
            start_at=start_at,
            end_at=end_at,
            omit_booking_id=omit_booking_id,
        ):
            raise HTTPException(
                409, "The instructor already has a booking during this time."
            )

    if route_id is not None:
        _route_service()(db, route_id, category, pickup, dropoff)
    elif kind in ("trial", "practical"):
        raise HTTPException(422, "Choose a predefined training route.")

    vehicle_query = select(Vehicle).where(
        Vehicle.active.is_(True), Vehicle.category == category
    )
    if vehicle_id is not None:
        vehicle_query = vehicle_query.where(Vehicle.id == vehicle_id)
    vehicles = db.scalars(vehicle_query.order_by(Vehicle.id)).all()
    if vehicle_id is not None and not vehicles:
        raise HTTPException(
            404, "An active vehicle in the selected category was not found."
        )
    selected_vehicle = next(
        (
            candidate
            for candidate in vehicles
            if not _booking_conflict(
                db,
                vehicle_id=candidate.id,
                start_at=start_at,
                end_at=end_at,
                omit_booking_id=omit_booking_id,
            )
        ),
        None,
    )
    if selected_vehicle is None:
        raise HTTPException(409, "No vehicle is available for this category and time.")
    return selected_vehicle.id, instructor_id


def list_availability(
    db: Session,
    *,
    category: str,
    kind: str,
    range_start: datetime,
    range_end: datetime,
    student_id: int | None = None,
    instructor_id: int | None = None,
    preferred_instructor_id: int | None = None,
    vehicle_id: int | None = None,
    route_id: int | None = None,
    pickup: str | None = None,
    dropoff: str | None = None,
) -> list[AvailabilitySlot]:
    """Generate open appointment starts from recurring hours and resource state."""
    if (
        range_start.tzinfo is None
        or range_end.tzinfo is None
        or range_end <= range_start
    ):
        raise HTTPException(422, "A valid timezone-aware search window is required.")
    if range_end - range_start > timedelta(days=MAX_AVAILABILITY_DAYS):
        raise HTTPException(422, "Availability can be requested for at most 31 days.")
    duration = duration_for(db, kind)
    if student_id is not None:
        _validate_student(db, student_id, kind)
    if route_id is not None:
        _route_service()(db, route_id, category, pickup, dropoff)

    Vehicle, Instructor = _external_models()
    vehicle_query = select(Vehicle).where(
        Vehicle.active.is_(True), Vehicle.category == category
    )
    if vehicle_id is not None:
        vehicle_query = vehicle_query.where(Vehicle.id == vehicle_id)
    vehicles = db.scalars(vehicle_query.order_by(Vehicle.id)).all()
    if not vehicles:
        return []

    instructor_ids: list[int | None]
    if kind in ("trial", "practical"):
        instructor_query = select(Instructor.id)
        if instructor_id is not None:
            instructor_query = instructor_query.where(Instructor.id == instructor_id)
        instructors = list(db.scalars(instructor_query.order_by(Instructor.id)).all())
        if preferred_instructor_id in instructors:
            instructors.sort(key=lambda item: (item != preferred_instructor_id, item))
        instructor_ids = instructors
    else:
        instructor_ids = [instructor_id] if instructor_id is not None else [None]

    settings = settings_for(db)
    zone = _timezone(settings["timezone_name"])
    schedules = db.scalars(
        select(RecurringSchedule).where(RecurringSchedule.active.is_(True))
    ).all()
    local_start = range_start.astimezone(zone).date()
    local_end = range_end.astimezone(zone).date()
    if (local_end - local_start).days > MAX_AVAILABILITY_DAYS:
        raise HTTPException(422, "Availability can be requested for at most 31 days.")

    now = datetime.now(UTC)
    earliest = now + timedelta(minutes=settings["minimum_notice_minutes"])
    latest = now + timedelta(days=settings["booking_horizon_days"])
    slots: list[AvailabilitySlot] = []
    current_day = local_start
    while current_day <= local_end:
        day_schedules = [
            item
            for item in schedules
            if item.weekday == current_day.weekday()
            and (item.category is None or item.category == category)
        ]
        if schedules and not day_schedules:
            current_day += timedelta(days=1)
            continue
        windows = (
            [(item.start_time, item.end_time) for item in day_schedules]
            if day_schedules
            else [(time(8, 0), time(18, 0))]
        )
        for opens, closes in windows:
            local_cursor = datetime.combine(current_day, opens, tzinfo=zone)
            local_close = datetime.combine(current_day, closes, tzinfo=zone)
            while local_cursor + timedelta(minutes=duration) <= local_close:
                slot_start = local_cursor.astimezone(UTC)
                slot_end = (local_cursor + timedelta(minutes=duration)).astimezone(UTC)
                local_cursor += timedelta(minutes=settings["slot_step_minutes"])
                if not earliest <= slot_start <= latest:
                    continue
                if slot_start < range_start.astimezone(
                    UTC
                ) or slot_end > range_end.astimezone(UTC):
                    continue
                if _booking_conflict(
                    db,
                    student_id=student_id,
                    start_at=slot_start,
                    end_at=slot_end,
                ):
                    continue
                for assigned_instructor in instructor_ids:
                    if assigned_instructor is not None:
                        from app.modules.instructors.service import eligible

                        if not eligible(
                            db, assigned_instructor, category, slot_start, slot_end
                        ):
                            continue
                        if _booking_conflict(
                            db,
                            instructor_id=assigned_instructor,
                            start_at=slot_start,
                            end_at=slot_end,
                        ):
                            continue
                    for vehicle in vehicles:
                        if _booking_conflict(
                            db,
                            vehicle_id=vehicle.id,
                            start_at=slot_start,
                            end_at=slot_end,
                        ):
                            continue
                        slots.append(
                            AvailabilitySlot(
                                start_at=slot_start,
                                end_at=slot_end,
                                category=category,
                                kind=kind,
                                instructor_id=assigned_instructor,
                                vehicle_id=vehicle.id,
                                preferred_instructor=(
                                    assigned_instructor is not None
                                    and assigned_instructor == preferred_instructor_id
                                ),
                            )
                        )
                        if len(slots) >= MAX_AVAILABILITY_RESULTS:
                            return slots
        current_day += timedelta(days=1)
    return slots


def update_settings(
    db: Session, request: SchedulingSettingsUpdate
) -> SchedulingSettings:
    _timezone(request.timezone_name)
    settings = db.get(SchedulingSettings, 1)
    if settings is None:
        settings = SchedulingSettings(id=1, **request.model_dump())
        db.add(settings)
    else:
        for name, value in request.model_dump().items():
            setattr(settings, name, value)
    db.flush()
    return settings


def create_recurring_schedule(db: Session, request) -> RecurringSchedule:
    schedule = RecurringSchedule(**request.model_dump(), active=True)
    db.add(schedule)
    db.flush()
    return schedule


def commit_or_conflict(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409, "That resource was booked by another request."
        ) from exc
