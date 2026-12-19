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
from app.modules.notifications.service import notify_student
from sqlalchemy.orm import Session

from app.modules.identity.models import OperationsAccount as Account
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
    category: str,
    start_at: datetime,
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
    if kind in ("practical", "test"):
        from app.modules.licensing.service import practical_eligibility
        from app.modules.instructors.service import SCHOOL

        eligibility = practical_eligibility(db, student.id, category, on=start_at.astimezone(SCHOOL).date())
        if not eligibility.eligible:
            raise HTTPException(403, eligibility.reason)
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
            db, student_id, kind, category, start_at, lock=True, omit_booking_id=omit_booking_id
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


def create_booking(db: Session, user: Account, request: BookingCreate) -> Booking:
    """Validate and flush a lesson/test reservation in the caller's transaction."""
    if request.kind == "test" and user.role not in ("manager", "staff"):
        raise HTTPException(403, "Only staff can schedule driving tests.")
    if user.role == "student":
        student_id = user.id
        if request.student_id is not None and request.student_id != user.id:
            raise HTTPException(403, "Students can only book for themselves.")
    elif user.role in ("manager", "staff"):
        student_id = request.student_id
    else:
        raise HTTPException(403, "This account cannot create a booking.")
    if request.kind in ("trial", "practical") and student_id is None:
        raise HTTPException(422, "A student is required for a lesson booking.")

    _validate_window(
        request.start_at, request.end_at, request.kind, db, request.category
    )
    selected_vehicle_id, instructor_id = _validate_resources(
        db,
        kind=request.kind,
        category=request.category,
        student_id=student_id,
        instructor_id=request.instructor_id,
        vehicle_id=request.vehicle_id,
        route_id=request.route_id,
        pickup=request.pickup,
        dropoff=request.dropoff,
        start_at=request.start_at,
        end_at=request.end_at,
    )
    booking = Booking(
        student_id=student_id,
        instructor_id=instructor_id,
        vehicle_id=selected_vehicle_id,
        route_id=request.route_id,
        category=request.category,
        start_at=request.start_at,
        end_at=request.end_at,
        status="confirmed",
        kind=request.kind,
        pickup=request.pickup,
        dropoff=request.dropoff,
        note=request.note,
    )
    db.add(booking)
    try:
        # First flush allocates the booking id before the ledger entry; the
        # reservation and booking still share the same database transaction.
        db.flush()
        if request.kind == "practical":
            reserve_credit, _settle_credit = _credit_service()
            reserve_credit(db, booking)
        if booking.student_id:
            notify_student(db, booking.student_id, "lesson_booking", "Booking confirmed",
                           f"{booking.kind.title()} session on {booking.start_at.isoformat()}.")
        _event(db, "booking.confirmed", booking, kind=booking.kind)
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409, "That resource was booked by another request."
        ) from exc
    except Exception:
        db.rollback()
        raise
    return booking


def _offer_waitlist(db: Session, booking: Booking) -> None:
    if booking.student_id is None:
        return
    zone = _timezone(settings_for(db)["timezone_name"])
    booking_day = booking.start_at.astimezone(zone).date()
    candidates = (
        select(WaitlistEntry)
        .where(
            WaitlistEntry.status == "waiting",
            WaitlistEntry.category == booking.category,
            WaitlistEntry.kind == booking.kind,
            WaitlistEntry.date_from <= booking_day,
            WaitlistEntry.date_to >= booking_day,
            (WaitlistEntry.preferred_instructor_id.is_(None))
            | (WaitlistEntry.preferred_instructor_id == booking.instructor_id),
        )
        .order_by(WaitlistEntry.created_at, WaitlistEntry.id)
    )
    candidate = None
    entries = db.execute(candidates.join(Account, Account.id == WaitlistEntry.student_id)
                         .add_columns(Account.preferred_windows))
    for entry, windows in entries:
        if windows and not matches_preferred_time(windows, booking.start_at, booking.end_at, zone):
            continue
        candidate = db.scalar(select(WaitlistEntry).where(
            WaitlistEntry.id == entry.id, WaitlistEntry.status == "waiting",
        ).with_for_update(skip_locked=True, of=WaitlistEntry).execution_options(populate_existing=True))
        if candidate is not None:
            break
    if candidate is None:
        return
    if candidate.preferred_instructor_id is None:
        candidate.preferred_instructor_id = booking.instructor_id
    candidate.status = "offered"
    candidate.offered_start_at = booking.start_at
    candidate.offered_end_at = booking.end_at
    candidate.offered_vehicle_id = booking.vehicle_id
    _event(
        db,
        "scheduling.waitlist_offer",
        student_id=candidate.student_id,
        waitlist_entry_id=candidate.id,
        start_at=booking.start_at.isoformat(),
        end_at=booking.end_at.isoformat(),
        category=booking.category,
    )


def cancel_booking(db: Session, booking: Booking, actor: Account) -> Booking:
    """Cancel a confirmed lesson and hand the newly-opened slot to the waitlist."""
    _assert_booking_access(booking, actor)
    if booking.status == "cancelled":
        return booking
    if booking.status != "confirmed":
        raise HTTPException(409, "Only confirmed bookings can be cancelled.")
    if actor.role == "student":
        lead = timedelta(hours=settings_for(db)["cancellation_notice_hours"])
        if booking.start_at.astimezone(UTC) < datetime.now(UTC) + lead:
            raise HTTPException(409, "This booking is within the cancellation window.")
    booking.status = "cancelled"
    db.flush()
    if booking.kind == "practical" and booking.student_id is not None:
        _reserve_credit, settle_credit = _credit_service()
        settle_credit(db, booking)
    if booking.student_id:
        notify_student(db, booking.student_id, "lesson_cancellation", "Booking cancelled",
                       f"{booking.kind.title()} session on {booking.start_at.isoformat()} cancelled.")
    _event(db, "booking.cancelled", booking)
    _offer_waitlist(db, booking)
    db.flush()
    return booking


def reschedule_booking(
    db: Session, booking: Booking, actor: Account, request: BookingReschedule
) -> Booking:
    """Move an existing confirmed lesson after rechecking all constraints."""
    _assert_booking_access(booking, actor)
    if booking.status != "confirmed":
        raise HTTPException(409, "Only confirmed bookings can be rescheduled.")
    if actor.role == "student":
        lead = timedelta(hours=settings_for(db)["cancellation_notice_hours"])
        if booking.start_at.astimezone(UTC) < datetime.now(UTC) + lead:
            raise HTTPException(409, "This booking is within the rescheduling window.")
    _validate_window(
        request.start_at, request.end_at, booking.kind, db, booking.category
    )
    selected_vehicle_id, instructor_id = _validate_resources(
        db,
        kind=booking.kind,
        category=booking.category,
        student_id=booking.student_id,
        instructor_id=(
            request.instructor_id
            if request.instructor_id is not None
            else booking.instructor_id
        ),
        vehicle_id=request.vehicle_id,
        route_id=booking.route_id,
        pickup=booking.pickup,
        dropoff=booking.dropoff,
        start_at=request.start_at,
        end_at=request.end_at,
        omit_booking_id=booking.id,
    )
    previous = {
        "start_at": booking.start_at.isoformat(),
        "end_at": booking.end_at.isoformat(),
    }
    booking.start_at = request.start_at
    booking.end_at = request.end_at
    booking.vehicle_id = selected_vehicle_id
    booking.instructor_id = instructor_id
    db.flush()
    _event(
        db,
        "booking.rescheduled",
        booking,
        previous=previous,
        start_at=booking.start_at.isoformat(),
        end_at=booking.end_at.isoformat(),
    )
    db.flush()
    return booking


def update_status(
    db: Session, booking: Booking, actor: Account, request: BookingStatusUpdate
) -> Booking:
    """Record attendance/no-show/completion and settle lesson credits once."""
    _assert_booking_access(booking, actor)
    target = request.status
    if target == booking.status:
        return booking
    transitions = {
        "confirmed": {"attended", "no_show"},
        "attended": {"completed"},
    }
    if target not in transitions.get(booking.status, set()):
        raise HTTPException(409, "That booking status transition is not allowed.")
    if actor.role == "student":
        raise HTTPException(403, "Students cannot update attendance or completion.")
    if actor.role == "instructor" and booking.instructor_id != actor.id:
        raise HTTPException(403, "Instructors can only update their assigned sessions.")
    booking.status = target
    if request.note is not None:
        booking.note = request.note
    db.flush()
    if (
        booking.kind == "practical"
        and booking.student_id is not None
        and target in ("completed", "no_show")
    ):
        _reserve_credit, settle_credit = _credit_service()
        settle_credit(db, booking)
    event_type = {
        "attended": "lesson.attended",
        "completed": "lesson.completed",
        "no_show": "lesson.no_show",
    }[target]
    _event(db, event_type, booking, status=target)
    db.flush()
    return booking


def _assert_booking_access(booking: Booking, actor: Account) -> None:
    if actor.role in ("manager", "staff"):
        return
    if actor.role == "student" and booking.student_id == actor.id:
        return
    if actor.role == "instructor" and booking.instructor_id == actor.id:
        return
    raise HTTPException(403, "This booking is not assigned to your account.")


def get_visible_booking(
    db: Session, booking_id: int, actor: Account, *, for_update: bool = False
) -> Booking:
    query = select(Booking).where(Booking.id == booking_id)
    if for_update:
        query = query.with_for_update()
    booking = db.scalar(query)
    if booking is None:
        raise HTTPException(404, "Booking not found.")
    _assert_booking_access(booking, actor)
    return booking


def list_bookings(
    db: Session,
    actor: Account,
    *,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    status: str | None = None,
    student_id: int | None = None,
    category: str | None = None,
    kind: str | None = None,
    limit: int = 100,
) -> list[Booking]:
    query = select(Booking)
    if actor.role == "student":
        query = query.where(Booking.student_id == actor.id)
    elif actor.role == "instructor":
        query = query.where(Booking.instructor_id == actor.id)
    elif actor.role not in ("manager", "staff"):
        raise HTTPException(403, "This account cannot view bookings.")
    if start_at is not None:
        query = query.where(Booking.start_at >= start_at)
    if end_at is not None:
        query = query.where(Booking.start_at < end_at)
    if status is not None:
        query = query.where(Booking.status == status)
    for value, column in ((student_id, Booking.student_id), (category, Booking.category), (kind, Booking.kind)):
        if value is not None:
            query = query.where(column == value)
    order = Booking.start_at.desc() if status == "completed" and student_id else Booking.start_at
    return db.scalars(query.order_by(order, Booking.id).limit(limit)).all()


def booking_views(db: Session, bookings: list[Booking]) -> list[dict]:
    """Add readable resource names for the calendar without N+1 lookups."""
    if not bookings:
        return []
    from sqlalchemy.orm import aliased

    from app.modules.fleet.models import Vehicle
    from app.modules.routes.models import Route

    student_account = aliased(Account)
    instructor_account = aliased(Account)
    details = db.execute(
        select(
            Booking.id,
            student_account.name,
            instructor_account.name,
            Vehicle.plate,
            Route.name,
        )
        .select_from(Booking)
        .outerjoin(student_account, student_account.id == Booking.student_id)
        .outerjoin(instructor_account, instructor_account.id == Booking.instructor_id)
        .outerjoin(Vehicle, Vehicle.id == Booking.vehicle_id)
        .outerjoin(Route, Route.id == Booking.route_id)
        .where(Booking.id.in_([booking.id for booking in bookings]))
    ).all()
    by_id = {
        row.id: {
            "student_name": row[1],
            "instructor_name": row[2],
            "vehicle_plate": row[3],
            "route_name": row[4],
        }
        for row in details
    }
    return [
        BookingRead.model_validate(booking).model_dump() | by_id.get(booking.id, {})
        for booking in bookings
    ]


def matches_preferred_time(windows: list[dict], start: datetime, end: datetime, zone: ZoneInfo) -> bool:
    local_start, local_end = start.astimezone(zone), end.astimezone(zone)
    if local_start.date() != local_end.date():
        return False
    return any(
        local_start.weekday() in window["weekdays"]
        and time.fromisoformat(window["start"]) <= local_start.time()
        and local_end.time() <= time.fromisoformat(window["end"])
        for window in windows
    )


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
        _validate_student(db, student_id, kind, category, range_start)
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
    student_profile = db.get(Account, student_id) if student_id else None
    preferred_windows = (student_profile.preferred_windows or []) if student_profile else []
    preferred_slots: list[AvailabilitySlot] = []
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
                preferred_time = matches_preferred_time(preferred_windows, slot_start, slot_end, zone)
                if not preferred_time and len(slots) >= MAX_AVAILABILITY_RESULTS:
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
                        results = preferred_slots if preferred_time else slots
                        if len(results) >= MAX_AVAILABILITY_RESULTS:
                            continue
                        results.append(
                            AvailabilitySlot(
                                start_at=slot_start,
                                end_at=slot_end,
                                category=category,
                                kind=kind,
                                instructor_id=assigned_instructor,
                                vehicle_id=vehicle.id,
                                preferred_time=preferred_time,
                                preferred_instructor=(
                                    assigned_instructor is not None
                                    and assigned_instructor == preferred_instructor_id
                                ),
                            )
                        )
                        if len(preferred_slots) >= MAX_AVAILABILITY_RESULTS:
                            return preferred_slots
                        if not preferred_windows and len(slots) >= MAX_AVAILABILITY_RESULTS:
                            return slots
        current_day += timedelta(days=1)
    return (preferred_slots + slots)[:MAX_AVAILABILITY_RESULTS]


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


def create_waitlist_entry(
    db: Session, user: Account, request: WaitlistCreate
) -> WaitlistEntry:
    if user.role == "student":
        student_id = user.id
    elif user.role in ("manager", "staff"):
        # Staff may create a waitlist entry on behalf of a selected student.
        raise HTTPException(422, "Staff-created waitlist entries require a student id.")
    else:
        raise HTTPException(403, "This account cannot join the waitlist.")
    _validate_student(db, student_id, request.kind, request.category, datetime.now(UTC))
    if request.route_id is not None:
        _route_service()(
            db, request.route_id, request.category, request.pickup, request.dropoff
        )
    entry = WaitlistEntry(
        student_id=student_id,
        category=request.category,
        kind=request.kind,
        preferred_instructor_id=request.preferred_instructor_id,
        route_id=request.route_id,
        pickup=request.pickup,
        dropoff=request.dropoff,
        date_from=request.date_from,
        date_to=request.date_to,
        status="waiting",
    )
    db.add(entry)
    db.flush()
    return entry


def list_waitlist(db: Session, actor: Account) -> list[WaitlistEntry]:
    query = select(WaitlistEntry)
    if actor.role == "student":
        query = query.where(WaitlistEntry.student_id == actor.id)
    elif actor.role not in ("manager", "staff"):
        raise HTTPException(403, "This account cannot view the waitlist.")
    return db.scalars(query.order_by(WaitlistEntry.created_at.desc()).limit(200)).all()


def cancel_waitlist_entry(
    db: Session, entry: WaitlistEntry, actor: Account
) -> WaitlistEntry:
    if actor.role not in ("manager", "staff") and not (
        actor.role == "student" and actor.id == entry.student_id
    ):
        raise HTTPException(403, "This waitlist entry is not assigned to your account.")
    if entry.status in ("booked", "cancelled"):
        return entry
    entry.status = "cancelled"
    db.flush()
    return entry


def accept_waitlist_offer(
    db: Session, entry: WaitlistEntry, actor: Account, vehicle_id: int
) -> Booking:
    from app.modules.scheduling.schemas import BookingCreate

    if actor.role != "student" or actor.id != entry.student_id:
        raise HTTPException(403, "Only the student may accept this waitlist offer.")
    if (
        entry.status != "offered"
        or entry.offered_start_at is None
        or entry.offered_end_at is None
        or entry.offered_vehicle_id != vehicle_id
    ):
        raise HTTPException(409, "This waitlist entry has no open offer.")
    booking = create_booking(
        db,
        actor,
        BookingCreate(
            category=entry.category,
            kind=entry.kind,
            start_at=entry.offered_start_at,
            end_at=entry.offered_end_at,
            instructor_id=entry.preferred_instructor_id,
            vehicle_id=vehicle_id,
            route_id=entry.route_id,
            pickup=entry.pickup,
            dropoff=entry.dropoff,
        ),
    )
    entry.status = "booked"
    db.flush()
    return booking


def commit_or_conflict(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409, "That resource was booked by another request."
        ) from exc
