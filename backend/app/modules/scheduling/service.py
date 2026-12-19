"""Scheduling rules and transactional booking operations.

Services flush but never commit. API handlers own the request transaction and
commit after a complete operation; PostgreSQL exclusion constraints close the
race left by availability pre-checks.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from app.modules.notifications.service import notify_student
from sqlalchemy.orm import Session

from app.modules.fleet.service import document_limits, eligible_vehicle, last_day
from app.modules.identity.models import OperationsAccount as Account
from app.modules.scheduling.models import (
    Booking,
    BookingJourneyEvent,
    RecurringSchedule,
    SchedulingEvent,
    SchedulingSettings,
    WaitlistEntry,
)
from app.modules.scheduling.schemas import (
    AvailabilitySlot,
    BookingJourneyUpdate,
    BookingReallocationBatch,
    BookingCreate,
    BookingRead,
    SessionJoin,
    BookingStatusUpdate,
    BookingReschedule,
    SchedulingSettingsUpdate,
    TeachingTimeCorrection,
    WaitlistCreate,
)
from app.modules.students.models import Student
from app.modules.instructors.service import InstructorCalendar
from app.modules.scheduling.calendar import Reservations
from app.modules.scheduling.physical import PhysicalReservation
from app.modules.automation.models import AutoBooking
from app.modules.routes.service import revoke_home_approvals_for_booking
from app.modules.scheduling.preferences import SlotPreferences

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
    "late_cancellation_minutes": 180,
    "max_trial_bookings": 1,
}


def settings_for(db: Session) -> dict:
    row = db.get(SchedulingSettings, 1)
    values = {name: getattr(row, name) for name in DEFAULT_SETTINGS} if row else {}
    return {**DEFAULT_SETTINGS, **values}


# Practical course durations are independent of the school trial setting.
LESSON_MINUTES = {"two_wheeler": 30, "four_wheeler": 45}
REFRESHER_MINUTES = 60
STUDENT_SEATS = {"two_wheeler": 1, "four_wheeler": 3}


def _physical_policy(db):
    # The policy module is delivered independently on the shared branch.
    try:
        from app.modules.scheduling.policy import get_policy
    except ModuleNotFoundError as exc:
        if exc.name != "app.modules.scheduling.policy":
            raise
        from types import SimpleNamespace
        return SimpleNamespace(car_minutes=45, scooter_minutes=30, refresher_minutes=60,
                               car_capacity=3, scooter_capacity=1, turnaround_minutes=0)
    if db is None:
        from types import SimpleNamespace
        return SimpleNamespace(car_minutes=45, scooter_minutes=30, refresher_minutes=60, car_capacity=3, scooter_capacity=1, turnaround_minutes=0)
    return get_policy(db)


def _travel_minutes(policy, direction: str) -> int:
    return int(getattr(policy, f"travel_{direction}_minutes", 0))


def _aware(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _physical_conflict(db, start_at, end_at, instructor_id=None, vehicle_id=None, omit_session_id=None):
    resources = []
    if instructor_id is not None:
        resources.append(PhysicalReservation.instructor_id == instructor_id)
    if vehicle_id is not None:
        resources.append(PhysicalReservation.vehicle_id == vehicle_id)
    if not resources:
        return False
    q = select(PhysicalReservation.session_id).where(
        PhysicalReservation.active.is_(True), PhysicalReservation.start_at < end_at,
        PhysicalReservation.end_at > start_at, or_(*resources))
    if omit_session_id is not None:
        q = q.where(PhysicalReservation.session_id != omit_session_id)
    return db.scalar(q.limit(1)) is not None


def _check_physical_window(db, start, end, category):
    settings = settings_for(db)
    zone = _timezone(settings["timezone_name"])
    start, end = start.astimezone(zone), end.astimezone(zone)
    schedules = db.scalars(select(RecurringSchedule).where(RecurringSchedule.active)).all()
    windows = [(r.start_time, r.end_time) for r in schedules
               if r.weekday == start.weekday() and r.category in (None, category)] if schedules else [(_physical_policy(db).opens, _physical_policy(db).closes)]
    if start.date() != end.date() or not any(a <= start.time() < end.time() <= b for a, b in windows):
        raise HTTPException(409, "The full session must fit within the school schedule.")


def duration_for(
    db: Session, kind: str, category: str | None = None, refresher: bool = False
) -> int:
    if kind == "practical" and category is not None:
        policy = _physical_policy(db)
        if refresher and category == "four_wheeler":
            return policy.refresher_minutes
        return policy.car_minutes if category == "four_wheeler" else policy.scooter_minutes
    key = {
        "trial": "trial_duration_minutes",
        "practical": "practical_duration_minutes",
        "test": "test_duration_minutes",
    }.get(kind)
    if key is None:
        raise HTTPException(
            422, "This booking kind cannot be created through scheduling."
        )
    return int(settings_for(db)[key])


def _is_refresher(category: str, start_at: datetime, end_at: datetime) -> bool:
    # shortcut: refresher is inferred from its 60-minute car length, not stored; add a column if lengths overlap.
    return category == "four_wheeler" and end_at - start_at == timedelta(minutes=REFRESHER_MINUTES)


def seat_capacity(category: str, kind: str, start_at: datetime, end_at: datetime) -> int:
    """Student seats a session offers; refreshers, tests and blocks are never shared."""
    if kind not in ("trial", "practical") or _is_refresher(category, start_at, end_at):
        return 1
    return STUDENT_SEATS[category]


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


def _teaching_service():
    from app.modules.billing.service import record_teaching_duration

    return record_teaching_duration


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
    if db.scalar(select(Booking.id).where(*clauses).limit(1)) is not None:
        return True
    if student_id is not None:
        # Special simulator/theory reservations live in their own resource
        # ledger. Student-row locking in both reservation paths serializes this
        # cross-table check with concurrent regular booking requests.
        from app.modules.scheduling.special import SpecialSession

        return db.scalar(
            select(SpecialSession.id)
            .where(
                SpecialSession.student_id == student_id,
                SpecialSession.status == "reserved",
                SpecialSession.start_at < end_at,
                SpecialSession.end_at > start_at,
            )
            .limit(1)
        ) is not None
    return False


def _validate_window(
    start_at: datetime, end_at: datetime, kind: str, db: Session, category: str,
    refresher: bool = False,
) -> None:
    if start_at.tzinfo is None or end_at.tzinfo is None:
        raise HTTPException(422, "Booking times must include a timezone.")
    if end_at <= start_at:
        raise HTTPException(422, "end_at must be after start_at.")
    if end_at - start_at != timedelta(
        minutes=duration_for(db, kind, category, refresher)
    ):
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
        else [(_physical_policy(db).opens, _physical_policy(db).closes)]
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
    query = select(Student).join(Account, Account.id == Student.id).where(
        Student.id == student_id, Account.active
    )
    if lock:
        query = query.with_for_update(of=Student)
    student = db.scalar(query)
    if student is None:
        raise HTTPException(404, "Student not found.")
    if kind in ("practical", "test"):
        from app.modules.licensing.service import practical_eligibility, require_test_window
        from app.modules.instructors.service import SCHOOL

        day = start_at.astimezone(SCHOOL).date()
        eligibility = practical_eligibility(db, student.id, category, on=day)
        if not eligibility.eligible:
            raise HTTPException(403, eligibility.reason)
        if kind == "test":
            require_test_window(db, student.id, category, day)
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
    if kind == "practical":
        from app.modules.billing.service import has_available_lesson_credit

        if not has_available_lesson_credit(
            db, student_id, category, booking_id=omit_booking_id
        ):
            raise HTTPException(409, "No lesson credits are available for this category.")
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
    physical_start_at: datetime | None = None,
    physical_end_at: datetime | None = None,
    omit_session_id: int | None = None,
) -> tuple[int, int | None]:
    resource_start = physical_start_at or start_at
    resource_end = physical_end_at or end_at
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
        raise HTTPException(409, "No eligible instructor is available for this lesson.")
    if instructor_id is not None:
        from app.modules.instructors.service import eligible

        # The no-op update is a row lock on PostgreSQL and a write reservation on
        # SQLite, where SELECT FOR UPDATE is ignored. Hold it until the caller's
        # booking transaction commits so a concurrent allocator sees this session.
        db.execute(update(_Instructor).where(_Instructor.id == instructor_id).values(
            active=_Instructor.active
        ))
        if not eligible(db, instructor_id, category, resource_start, resource_end):
            raise HTTPException(
                409, "The instructor is unavailable for this category and time."
            )
        if _booking_conflict(
            db,
            instructor_id=instructor_id,
            start_at=resource_start,
            end_at=resource_end,
            omit_booking_id=omit_booking_id,
        ) or _physical_conflict(db, resource_start, resource_end, instructor_id=instructor_id, omit_session_id=omit_session_id):
            raise HTTPException(
                409, "The instructor already has a booking during this time."
            )

    if route_id is not None:
        _route_service()(db, route_id, category, pickup, dropoff,
                         minutes=(end_at - start_at).total_seconds() / 60)
    elif kind in ("trial", "practical"):
        raise HTTPException(422, "Choose a predefined training route.")

    policy = _physical_policy(db)
    if instructor_id in policy.emergency_instructor_ids:
        raise HTTPException(409, "This instructor is reserved for disruption recovery.")
    vehicle_query = select(Vehicle).where(
        eligible_vehicle(resource_end), Vehicle.category == category,
        Vehicle.id.not_in(policy.emergency_vehicle_ids)
    )
    if vehicle_id is not None:
        vehicle_query = vehicle_query.where(Vehicle.id == vehicle_id)
        selected_vehicle = db.scalar(vehicle_query)
        if selected_vehicle is None:
            raise HTTPException(404, "An active vehicle in the selected category was not found.")
        if _booking_conflict(db, vehicle_id=vehicle_id, start_at=resource_start, end_at=resource_end,
                             omit_booking_id=omit_booking_id) or _physical_conflict(db, resource_start, resource_end, vehicle_id=vehicle_id, omit_session_id=omit_session_id):
            raise HTTPException(409, "That vehicle is already booked during this time.")
    else:
        if student_id is not None and kind in ("trial", "practical"):
            preferences, _ = _matching_preferences(db, student_id, start_at, end_at)
            if preferences.vehicles is not None:
                vehicle_query = vehicle_query.where(Vehicle.id.in_(preferences.vehicles))
        # Concurrent automatic allocations should choose different unlocked vehicles.
        overlap = select(Booking.id).where(
            Booking.vehicle_id == Vehicle.id, Booking.status.in_(ACTIVE_STATUSES),
            Booking.start_at < resource_end, Booking.end_at > resource_start,
        )
        physical_overlap = select(PhysicalReservation.session_id).where(PhysicalReservation.vehicle_id == Vehicle.id, PhysicalReservation.active.is_(True), PhysicalReservation.start_at < resource_end, PhysicalReservation.end_at > resource_start)
        if omit_session_id is not None:
            physical_overlap = physical_overlap.where(PhysicalReservation.session_id != omit_session_id)
        if omit_booking_id is not None:
            overlap = overlap.where(Booking.id != omit_booking_id)
        selected_vehicle = db.scalar(vehicle_query.where(~overlap.exists(), ~physical_overlap.exists())
                                     .order_by(Vehicle.id).limit(1).with_for_update(skip_locked=True))
    if selected_vehicle is None:
        raise HTTPException(409, "No vehicle is available for this category and time.")
    # Serialize allocation with breakdowns and document renewals, then recheck
    # on a fresh statement after any lock wait.
    db.execute(update(Vehicle).where(Vehicle.id == selected_vehicle.id).values(
        active=Vehicle.active
    ))
    if not db.scalar(select(Vehicle.id).where(
        Vehicle.id == selected_vehicle.id, Vehicle.category == category, eligible_vehicle(resource_end)
    )):
        raise HTTPException(409, "Vehicle eligibility changed. Choose a different slot.")
    if _physical_conflict(db, resource_start, resource_end, vehicle_id=selected_vehicle.id, omit_session_id=omit_session_id):
        raise HTTPException(409, "That vehicle is already booked during this time.")
    return selected_vehicle.id, instructor_id


def _matching_preferences(db: Session, student_id: int, start_at: datetime, end_at: datetime):
    account = db.get(Account, student_id)
    windows = (account.preferred_windows or []) if account else []
    preferences = SlotPreferences(db, student_id, windows)
    zone = _timezone(settings_for(db)["timezone_name"])
    preferred_time = matches_preferred_time(preferences.windows, start_at, end_at, zone)
    return preferences, preferred_time


def _automatic_resource_pairs(
    db: Session,
    *,
    student_id: int,
    category: str,
    start_at: datetime,
    end_at: datetime,
    physical_start_at: datetime,
    physical_end_at: datetime,
    instructor_id: int | None,
    vehicle_id: int | None,
) -> list[tuple[int, int | None]]:
    """Return deterministic, preference-compatible resource pairs for a lesson."""
    if instructor_id is not None and vehicle_id is not None:
        # An explicit staff/student choice is intentional; preferences guide
        # suggestions and automatic assignment rather than blocking overrides.
        return [(instructor_id, vehicle_id)]
    policy = _physical_policy(db)
    if instructor_id is None:
        calendar = InstructorCalendar(db, physical_start_at, physical_end_at)
        instructors = [
            ident for ident in sorted(calendar.instructors)
            if ident not in policy.emergency_instructor_ids
            and calendar.eligible(ident, category, physical_start_at, physical_end_at)
        ]
    else:
        instructors = [instructor_id]

    preferences, preferred_time = _matching_preferences(
        db, student_id, start_at, end_at
    )
    # Keep automatic selection inside the SKIP LOCKED query. Expanding every
    # car into an explicit vehicle ID would make all requests wait on car one.
    pairs = [
        (coach, vehicle_id)
        for coach in instructors
        if (not preferences.windows or preferred_time)
        and (preferences.coaches is None or coach in preferences.coaches)
        and (vehicle_id is None or preferences.vehicles is None or vehicle_id in preferences.vehicles)
    ]
    if not pairs and preferences.active:
        raise HTTPException(
            409, "No available resources satisfy the learner's matching preferences."
        )
    return sorted(pairs, key=lambda pair: (pair[0], pair[1]))


def _matching_shared_session(
    db: Session,
    user: Account,
    request: BookingCreate,
    student_id: int,
) -> Booking | None:
    """Join a compatible session at the requested anchor before allocating new resources."""
    if request.kind not in ("trial", "practical"):
        return None
    session_key = func.coalesce(Booking.session_id, Booking.id)
    candidate_ids = db.scalars(
        select(session_key)
        .join(PhysicalReservation, PhysicalReservation.session_id == session_key)
        .where(
            PhysicalReservation.active.is_(True),
            PhysicalReservation.capacity > 1,
            PhysicalReservation.turn_minutes == int((request.end_at - request.start_at).total_seconds() // 60),
            PhysicalReservation.start_at <= request.start_at,
            PhysicalReservation.end_at > request.start_at,
            Booking.category == request.category,
            Booking.kind == request.kind,
        )
        .group_by(session_key, PhysicalReservation.start_at, PhysicalReservation.end_at,
                  PhysicalReservation.capacity, PhysicalReservation.turn_minutes)
        .having(func.coalesce(func.min(PhysicalReservation.teaching_start_at), func.min(Booking.start_at)) == request.start_at)
        .order_by(session_key)
    ).all()
    for session_id in candidate_ids:
        seats = db.scalars(select(Booking).where(
            session_key == session_id, Booking.status.in_(ACTIVE_STATUSES)
        ).order_by(Booking.start_at, Booking.id)).all()
        if not seats or any(
            (seat.category, seat.kind, seat.route_id)
            != (request.category, request.kind, request.route_id)
            for seat in seats
        ):
            continue
        if request.instructor_id is not None and seats[0].instructor_id != request.instructor_id:
            continue
        if request.vehicle_id is not None and seats[0].vehicle_id != request.vehicle_id:
            continue
        try:
            with db.begin_nested():
                return join_session(
                    db,
                    user,
                    session_id,
                    SessionJoin(
                        student_id=student_id if user.role in ("manager", "staff") else None,
                        pickup=request.pickup,
                        dropoff=request.dropoff,
                        note=request.note,
                    ),
                )
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
    return None


def _guard_provisional(db, student_id, category):
    # Caller holds the same student lock used by the deadline worker.
    if db.scalar(select(AutoBooking.id).join(Booking, Booking.id == AutoBooking.booking_id).where(
        AutoBooking.student_id == student_id, AutoBooking.status == "provisional",
        Booking.category == category, Booking.status == "confirmed",
    ).limit(1)):
        raise HTTPException(409, "Confirm, move or cancel your provisional lesson before booking another.")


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
        request.start_at, request.end_at, request.kind, db, request.category,
        request.refresher,
    )
    policy = _physical_policy(db)
    capacity = seat_capacity(
        request.category, request.kind, request.start_at, request.end_at
    )
    turn_minutes = int((request.end_at - request.start_at).total_seconds() // 60)
    buffer = policy.turnaround_minutes
    teaching_end = request.start_at + timedelta(
        minutes=capacity * turn_minutes + max(0, capacity - 1) * buffer
    )
    physical_start = request.start_at - timedelta(minutes=_travel_minutes(policy, "before"))
    physical_end = teaching_end + timedelta(minutes=_travel_minutes(policy, "after"))
    _check_physical_window(db, request.start_at, teaching_end, request.category)

    # Reuse an open, compatible peak session first. The reservation row is locked
    # by join_session before it checks the free turn, so a concurrent request can
    # neither overfill it nor claim the same turn.
    # Explicit resource selections promise the exact turn shown to the learner.
    if student_id is not None and capacity > 1 and request.instructor_id is None and request.vehicle_id is None:
        # No session row exists for the first request. Serialize discovery at
        # this category and instant so peers see the newly committed seats.
        if db.get_bind().dialect.name == "postgresql":
            key = f"firstgear:session:{request.category}:{int(request.start_at.timestamp())}"
            db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0))))
        elif db.get_bind().dialect.name == "sqlite":
            # Acquire the SQLite writer lock before reading even an empty pool.
            db.execute(update(PhysicalReservation).where(False).values(active=False))
        shared = _matching_shared_session(db, user, request, student_id)
        if shared is not None:
            return shared

    if request.kind in ("trial", "practical") and student_id is not None:
        pairs = _automatic_resource_pairs(
            db,
            student_id=student_id,
            category=request.category,
            start_at=request.start_at,
            end_at=request.end_at,
            physical_start_at=physical_start,
            physical_end_at=physical_end,
            instructor_id=request.instructor_id,
            vehicle_id=request.vehicle_id,
        )
        if not pairs:
            raise HTTPException(409, "No compatible instructor and vehicle are available.")
    else:
        pairs = [(request.instructor_id, request.vehicle_id)]

    last_conflict = None
    selected_vehicle_id = instructor_id = None
    for candidate_instructor, candidate_vehicle in pairs:
        try:
            selected_vehicle_id, instructor_id = _validate_resources(
                db,
                kind=request.kind,
                category=request.category,
                student_id=student_id,
                instructor_id=candidate_instructor,
                vehicle_id=candidate_vehicle,
                route_id=request.route_id,
                pickup=request.pickup,
                dropoff=request.dropoff,
                start_at=request.start_at,
                end_at=request.end_at,
                physical_start_at=physical_start,
                physical_end_at=physical_end,
            )
            break
        except HTTPException as exc:
            if exc.status_code != 409 or len(pairs) == 1:
                raise
            last_conflict = exc
            # Another transaction may have created the matching peak session
            # while this request waited for its instructor lock. Recheck before
            # advancing to the next coach/vehicle pair.
            if student_id is not None:
                shared = _matching_shared_session(db, user, request, student_id)
                if shared is not None:
                    return shared
    if selected_vehicle_id is None:
        if last_conflict is not None:
            raise last_conflict
        raise HTTPException(409, "No compatible instructor and vehicle are available.")
    if request.kind == "practical":
        _guard_provisional(db, student_id, request.category)
    if request.kind == "test" and student_id is not None:
        from app.modules.billing.service import require_test_payment
        require_test_payment(db, student_id, request.category)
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
        booking.session_id = booking.id  # first seat names the shared session
        db.add(PhysicalReservation(session_id=booking.id, instructor_id=instructor_id, vehicle_id=selected_vehicle_id, start_at=physical_start, teaching_start_at=request.start_at, end_at=physical_end, capacity=capacity, turn_minutes=turn_minutes, turnaround_minutes=buffer, active=True))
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
        if not db.in_nested_transaction():
            db.rollback()
        raise HTTPException(
            409, "That resource was booked by another request."
        ) from exc
    except Exception:
        if not db.in_nested_transaction():
            db.rollback()
        raise
    return booking


def join_session(db: Session, user: Account, session_id: int, request: SessionJoin) -> Booking:
    """Take one seat in an existing shared lesson, serialized on the session's live seats."""
    if user.role == "student":
        student_id = user.id
        if request.student_id is not None and request.student_id != user.id:
            raise HTTPException(403, "Students can only join for themselves.")
    elif user.role in ("manager", "staff"):
        if request.student_id is None:
            raise HTTPException(422, "Choose a learner to join this lesson.")
        student_id = request.student_id
    else:
        raise HTTPException(403, "This account cannot join a lesson.")

    # SELECT FOR UPDATE is ignored by SQLite. A no-op update serializes seat
    # selection on both supported databases and remains held through transaction
    # commit, so simultaneous callers see the preceding committed seat.
    db.execute(update(PhysicalReservation).where(
        PhysicalReservation.session_id == session_id,
        PhysicalReservation.active.is_(True),
    ).values(active=PhysicalReservation.active))
    reservation = db.scalar(select(PhysicalReservation).where(
        PhysicalReservation.session_id == session_id, PhysicalReservation.active.is_(True)
    ).execution_options(populate_existing=True))
    if reservation is None:
        raise HTTPException(404, "Shared lesson not found or no longer open.")
    key = func.coalesce(Booking.session_id, Booking.id)
    seats = db.scalars(select(Booking).where(key == session_id, Booking.status.in_(ACTIVE_STATUSES)).order_by(Booking.id)).all()
    if not seats:
        raise HTTPException(404, "Shared lesson not found or no longer open.")
    seat = seats[0]
    if seat.kind not in ("trial", "practical") or seat.status != "confirmed":
        raise HTTPException(409, "This session cannot be joined.")
    start = _aware(reservation.teaching_start_at or db.scalar(select(func.min(Booking.start_at)).where(key == session_id)))
    if any(row.student_id == student_id for row in seats):
        raise HTTPException(409, "The student already has a seat in this session.")
    policy = _physical_policy(db)
    refresher = (seat.kind == "practical" and seat.category == "four_wheeler"
                 and reservation.capacity == 1 and reservation.turn_minutes == policy.refresher_minutes
                 and policy.refresher_minutes != policy.car_minutes)
    _validate_window(start, start + timedelta(minutes=reservation.turn_minutes), seat.kind, db, seat.category, refresher)
    occupied = {_aware(row.start_at) for row in seats}
    turn_start = next((start + timedelta(minutes=i * (reservation.turn_minutes + reservation.turnaround_minutes))
                       for i in range(reservation.capacity)
                       if start + timedelta(minutes=i * (reservation.turn_minutes + reservation.turnaround_minutes)) not in occupied), None)
    if turn_start is None or len(seats) >= reservation.capacity:
        raise HTTPException(409, "No seats are left in this lesson.")
    turn_end = turn_start + timedelta(minutes=reservation.turn_minutes)
    if turn_end > _aware(reservation.end_at):
        raise HTTPException(409, "This historical session cannot accept additional seats.")
    _validate_student(db, student_id, seat.kind, seat.category, turn_start, lock=True)
    if seat.kind == "practical":
        _guard_provisional(db, student_id, seat.category)
    if _booking_conflict(db, student_id=student_id, start_at=turn_start, end_at=turn_end):
        raise HTTPException(409, "The student already has a booking during this time.")
    preferences, preferred_time = _matching_preferences(
        db, student_id, turn_start, turn_end
    )
    mismatches = preferences.mismatches(
        seat.vehicle_id, seat.instructor_id, preferred_time
    )
    if mismatches:
        raise HTTPException(
            409,
            "This shared turn does not match the learner's preferences: "
            + ", ".join(mismatches)
            + ".",
        )
    session_teaching_end = start + timedelta(
        minutes=reservation.capacity * reservation.turn_minutes
        + max(0, reservation.capacity - 1) * reservation.turnaround_minutes
    )
    _check_physical_window(db, start, session_teaching_end, seat.category)
    from app.modules.instructors.service import eligible
    Vehicle, _ = _external_models()
    if not eligible(db, seat.instructor_id, seat.category,
                    _aware(reservation.start_at), _aware(reservation.end_at)):
        raise HTTPException(409, "The instructor is unavailable for this session.")
    if not db.scalar(select(Vehicle.id).where(Vehicle.id == seat.vehicle_id, Vehicle.category == seat.category, eligible_vehicle(_aware(reservation.end_at)))):
        raise HTTPException(409, "The vehicle is no longer eligible for this session.")
    _route_service()(db, seat.route_id, seat.category, request.pickup, request.dropoff, minutes=reservation.turn_minutes)

    booking = Booking(
        student_id=student_id, instructor_id=seat.instructor_id, vehicle_id=seat.vehicle_id,
        route_id=seat.route_id, session_id=session_id, category=seat.category,
        start_at=turn_start, end_at=turn_end, status="confirmed", kind=seat.kind,
        pickup=request.pickup, dropoff=request.dropoff, note=request.note,
    )
    db.add(booking)
    try:
        db.flush()
        if booking.kind == "practical":
            _credit_service()[0](db, booking)
        notify_student(db, student_id, "lesson_booking", "Booking confirmed",
                       f"{booking.kind.title()} session on {booking.start_at.isoformat()}.")
        _event(db, "booking.joined", booking, kind=booking.kind, session_id=session_id)
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "That resource was booked by another request.") from exc
    except Exception:
        db.rollback()
        raise
    return booking


def open_sessions(db: Session, *, range_start: datetime, range_end: datetime, category: str | None = None) -> list[dict]:
    """Future shared lessons with free seats. No other learner is identified."""
    key = func.coalesce(Booking.session_id, Booking.id)
    rows = db.execute(
        select(key, func.min(Booking.id), func.count(Booking.id), func.min(Booking.start_at))
        .join(PhysicalReservation, PhysicalReservation.session_id == key)
        .where(
            PhysicalReservation.active.is_(True), Booking.status.in_(ACTIVE_STATUSES), Booking.kind.in_(("trial", "practical")),
            Booking.start_at >= max(range_start, datetime.now(UTC)), Booking.start_at < range_end,
            *([Booking.category == category] if category else []),
        )
        .group_by(key).order_by(func.min(Booking.start_at), key).limit(200)
    ).all()
    session_ids = [row[0] for row in rows]
    anchors = dict(db.execute(
        select(key, func.min(Booking.start_at))
        .where(key.in_(session_ids))
        .group_by(key)
    ).all()) if session_ids else {}
    first = {b.id: b for b in db.scalars(select(Booking).where(Booking.id.in_([r[1] for r in rows])))}
    from app.modules.fleet.models import Vehicle

    plates = dict(db.execute(select(Vehicle.id, Vehicle.plate)).all())
    names = dict(db.execute(select(Account.id, Account.name).where(
        Account.id.in_({b.instructor_id for b in first.values() if b.instructor_id})
    )).all())
    result = []
    policy = _physical_policy(db)
    for session_id, first_id, taken, first_start in rows:
        b = first[first_id]
        physical = db.get(PhysicalReservation, session_id)
        if physical is None or not physical.active:
            continue
        total = physical.capacity
        if taken < total:
            result.append({
                "session_id": session_id, "category": b.category, "kind": b.kind,
                "start_at": physical.teaching_start_at or anchors.get(session_id, first_start),
                "end_at": _aware(physical.end_at) - timedelta(minutes=_travel_minutes(policy, "after")),
                "instructor_id": b.instructor_id,
                "instructor_name": names.get(b.instructor_id), "vehicle_id": b.vehicle_id,
                "vehicle_plate": plates.get(b.vehicle_id), "route_id": b.route_id,
                "seats_total": total, "seats_taken": taken, "seats_left": total - taken,
            })
    return result


@dataclass(frozen=True)
class ReleasedSlot:
    """Keep the original resources intact while a booking is moved."""
    student_id: int | None
    category: str
    kind: str
    instructor_id: int | None
    vehicle_id: int
    start_at: datetime
    end_at: datetime

    @classmethod
    def from_booking(cls, row: Booking):
        return cls(row.student_id, row.category, row.kind, row.instructor_id,
                   row.vehicle_id, _aware(row.start_at), _aware(row.end_at))


def _other_active_seats(db: Session, booking: Booking) -> int:
    return db.scalar(
        select(func.count(Booking.id)).where(
            func.coalesce(Booking.session_id, Booking.id) == (booking.session_id or booking.id),
            Booking.id != booking.id,
            Booking.status.in_(ACTIVE_STATUSES),
        )
    ) or 0


def _offer_waitlist(db: Session, booking: Booking | ReleasedSlot) -> None:
    if booking.kind not in ("trial", "practical") or booking.instructor_id is None:
        return
    policy = _physical_policy(db)
    start_at, end_at = _aware(booking.start_at), _aware(booking.end_at)
    resource_start = start_at - timedelta(minutes=_travel_minutes(policy, "before"))
    resource_end = end_at + timedelta(minutes=_travel_minutes(policy, "after"))
    # Invitations are not reservations. An intervening booking can fill the
    # slot, so never send a second overlapping offer for the same resources.
    if db.scalar(select(WaitlistEntry.id).where(
        WaitlistEntry.status == "offered",
        WaitlistEntry.offered_start_at < resource_end,
        WaitlistEntry.offered_end_at > resource_start,
        or_(WaitlistEntry.offered_vehicle_id == booking.vehicle_id,
            WaitlistEntry.preferred_instructor_id == booking.instructor_id),
    ).limit(1)) is not None:
        return
    zone = _timezone(settings_for(db)["timezone_name"])
    booking_day = start_at.astimezone(zone).date()
    candidates = (
        select(WaitlistEntry)
        .where(
            WaitlistEntry.status == "waiting",
            WaitlistEntry.student_id != booking.student_id,
            Account.active,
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
        if windows and not matches_preferred_time(windows, start_at, end_at, zone):
            continue
        preferences = SlotPreferences(db, entry.student_id, windows or [])
        preferred_time = matches_preferred_time(
            preferences.windows, start_at, end_at, zone
        )
        if preferences.mismatches(
            booking.vehicle_id, booking.instructor_id, preferred_time
        ):
            continue
        # A cancellation must succeed even if the slot or a waiting learner
        # is no longer eligible. Recheck everything again at acceptance.
        try:
            _validate_window(start_at, end_at, booking.kind, db, booking.category,
                             _is_refresher(booking.category, start_at, end_at))
            _validate_student(db, entry.student_id, entry.kind, entry.category, start_at)
            _route_service()(db, entry.route_id, entry.category, entry.pickup, entry.dropoff,
                             minutes=(end_at - start_at).total_seconds() / 60)
        except HTTPException as exc:
            if exc.status_code not in (403, 404, 409, 422):
                raise
            continue
        if _booking_conflict(db, student_id=entry.student_id,
                             start_at=start_at, end_at=end_at):
            continue
        if _booking_conflict(db, instructor_id=booking.instructor_id,
                             vehicle_id=booking.vehicle_id,
                             start_at=resource_start, end_at=resource_end) or _physical_conflict(
                                 db, resource_start, resource_end,
                                 instructor_id=booking.instructor_id,
                                 vehicle_id=booking.vehicle_id,
                             ):
            continue
        from app.modules.instructors.service import eligible
        Vehicle, _ = _external_models()
        if not eligible(db, booking.instructor_id, booking.category, resource_start, resource_end):
            return
        if not db.scalar(select(Vehicle.id).where(Vehicle.id == booking.vehicle_id,
                                                  eligible_vehicle(end_at))):
            return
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
    candidate.offered_start_at = start_at
    candidate.offered_end_at = end_at
    candidate.offered_vehicle_id = booking.vehicle_id
    notify_student(
        db,
        candidate.student_id,
        "lesson_booking",
        "A lesson slot is available",
        f"A {booking.kind} slot is available on {start_at.isoformat()}. Accept it to confirm.",
    )
    _event(
        db,
        "scheduling.waitlist_offer",
        student_id=candidate.student_id,
        waitlist_entry_id=candidate.id,
        start_at=start_at.isoformat(),
        end_at=end_at.isoformat(),
        category=booking.category,
    )


def cancel_booking(db: Session, booking: Booking, actor: Account) -> Booking:
    """Cancel a confirmed lesson and hand the newly-opened slot to the waitlist."""
    _assert_booking_access(booking, actor)
    if booking.status == "cancelled":
        return booking
    if booking.status != "confirmed":
        raise HTTPException(409, "Only confirmed bookings can be cancelled.")
    late_cancellation = False
    if actor.role == "student":
        now = datetime.now(UTC)
        if booking.start_at.astimezone(UTC) <= now:
            raise HTTPException(409, "A lesson that has started cannot be cancelled.")
        late_cancellation = booking.start_at.astimezone(UTC) < now + timedelta(
            minutes=_physical_policy(db).cancellation_minutes
        )
    db.scalar(select(PhysicalReservation).where(PhysicalReservation.session_id == (booking.session_id or booking.id)).with_for_update())
    booking.status = "cancelled"
    booking.journey_state = "cancelled"
    db.flush()
    if booking.kind == "practical" and booking.student_id is not None:
        _reserve_credit, settle_credit = _credit_service()
        if late_cancellation:
            settle_credit(db, booking, consume_cancellation=True)
        else:
            settle_credit(db, booking)
    if booking.student_id:
        notify_student(db, booking.student_id, "lesson_cancellation", "Booking cancelled",
                       f"{booking.kind.title()} session on {booking.start_at.isoformat()} cancelled.")
    _event(db, "booking.cancelled", booking)
    if not _other_active_seats(db, booking):  # vehicle and coach stay taken while others remain
        reservation = db.scalar(select(PhysicalReservation).where(PhysicalReservation.session_id == (booking.session_id or booking.id)).with_for_update())
        if reservation is not None:
            reservation.active = False
            db.flush()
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
    if _other_active_seats(db, booking):
        raise HTTPException(
            409, "This lesson is shared. Cancel your seat and join another session, or ask staff to reallocate the whole session."
        )
    reservation = db.scalar(select(PhysicalReservation).where(PhysicalReservation.session_id == (booking.session_id or booking.id)).with_for_update())
    policy = _physical_policy(db)
    refresher = (booking.kind == "practical" and booking.category == "four_wheeler"
                 and reservation is not None and reservation.capacity == 1
                 and reservation.turn_minutes == policy.refresher_minutes
                 and policy.refresher_minutes != policy.car_minutes)
    _validate_window(
        request.start_at, request.end_at, booking.kind, db, booking.category, refresher,
    )
    capacity = reservation.capacity if reservation is not None else 1
    turn_minutes = reservation.turn_minutes if reservation is not None else int(
        (request.end_at - request.start_at).total_seconds() // 60
    )
    turnaround = reservation.turnaround_minutes if reservation is not None else policy.turnaround_minutes
    teaching_end = request.start_at + timedelta(
        minutes=capacity * turn_minutes + max(0, capacity - 1) * turnaround
    )
    physical_start = request.start_at - timedelta(minutes=_travel_minutes(policy, "before"))
    physical_end = teaching_end + timedelta(minutes=_travel_minutes(policy, "after"))
    _check_physical_window(db, request.start_at, teaching_end, booking.category)
    revoke_home_approvals_for_booking(db, booking)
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
        physical_start_at=physical_start,
        physical_end_at=physical_end,
        omit_session_id=booking.session_id or booking.id,
    )
    released = ReleasedSlot.from_booking(booking)
    previous = {
        "instructor_id": booking.instructor_id,
        "start_at": booking.start_at.isoformat(),
        "end_at": booking.end_at.isoformat(),
    }
    booking.start_at = request.start_at
    booking.end_at = request.end_at
    booking.vehicle_id = selected_vehicle_id
    booking.instructor_id = instructor_id
    booking.journey_state = "scheduled"
    if reservation is not None:
        reservation.start_at = physical_start
        reservation.teaching_start_at = request.start_at
        reservation.end_at = physical_end
        reservation.vehicle_id = selected_vehicle_id
        reservation.instructor_id = instructor_id
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "The replacement slot was just reserved. Your original booking is intact.") from exc
    _event(
        db,
        "booking.rescheduled",
        booking,
        previous=previous,
        start_at=booking.start_at.isoformat(),
        end_at=booking.end_at.isoformat(),
    )
    db.flush()
    _offer_waitlist(db, released)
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
    now = datetime.now(UTC)
    if target in ("attended", "no_show") and booking.start_at.astimezone(UTC) > now:
        raise HTTPException(409, "Attendance can only be recorded once the session starts.")
    if target == "attended":
        booking.actual_teaching_started_at = (
            getattr(booking, "actual_teaching_started_at", None) or now
        )
        booking.journey_state = "in_progress"
    elif target == "completed":
        started_at = getattr(booking, "actual_teaching_started_at", None)
        if started_at is None:
            raise HTTPException(409, "Teaching must be started before it can be completed.")
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=UTC)
            booking.actual_teaching_started_at = started_at
        if now <= started_at:
            raise HTTPException(409, "Teaching end time must be after its start time.")
        booking.actual_teaching_ended_at = (
            getattr(booking, "actual_teaching_ended_at", None) or now
        )
        booking.journey_state = "completed"
    elif target == "no_show":
        booking.journey_state = "no_show"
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
    if target == "completed" and booking.kind == "practical":
        _teaching_service()(db, booking, actor_id=actor.id)
    event_type = {
        "attended": "lesson.attended",
        "completed": "lesson.completed",
        "no_show": "lesson.no_show",
    }[target]
    _event(db, event_type, booking, status=target)
    db.flush()
    if isinstance(booking, Booking) and booking.status not in ACTIVE_STATUSES:
        db.flush()
        if not _other_active_seats(db, booking):
            physical = db.scalar(select(PhysicalReservation).where(PhysicalReservation.session_id == (booking.session_id or booking.id)).with_for_update())
            if physical is not None:
                physical.active = False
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
    from app.integrations.maps import google_directions_url

    student_account = aliased(Account)
    instructor_account = aliased(Account)
    details = db.execute(
        select(
            Booking.id,
            student_account.name,
            instructor_account.name,
            Vehicle.plate,
            Route.name,
            Route.checkpoints,
        )
        .select_from(Booking)
        .outerjoin(student_account, student_account.id == Booking.student_id)
        .outerjoin(instructor_account, instructor_account.id == Booking.instructor_id)
        .outerjoin(Vehicle, Vehicle.id == Booking.vehicle_id)
        .outerjoin(Route, Route.id == Booking.route_id)
        .where(Booking.id.in_([booking.id for booking in bookings]))
    ).all()
    booking_by_id = {booking.id: booking for booking in bookings}
    by_id = {
        row.id: {
            "student_name": row[1],
            "instructor_name": row[2],
            "vehicle_plate": row[3],
            "route_name": row[4],
            "directions_url": (
                google_directions_url(booking.pickup, booking.dropoff, row[5] or [])
                if booking.route_id and booking.pickup and booking.dropoff
                else None
            ),
        }
        for row in details
        for booking in (booking_by_id[row.id],)
    }
    return [
        BookingRead.model_validate(booking).model_dump()
        | {"session_id": booking.session_id or booking.id}
        | by_id.get(booking.id, {})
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
    omit_booking_id: int | None = None,
    refresher: bool = False,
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
    duration = duration_for(db, kind, category, refresher)
    if student_id is not None and kind != "test":
        _validate_student(db, student_id, kind, category, range_start, omit_booking_id=omit_booking_id)
    if route_id is not None:
        _route_service()(db, route_id, category, pickup, dropoff, minutes=duration)

    Vehicle, _ = _external_models()
    vehicle_query = select(Vehicle).where(
        eligible_vehicle(range_start), Vehicle.category == category
    )
    if vehicle_id is not None:
        vehicle_query = vehicle_query.where(Vehicle.id == vehicle_id)
    vehicles = db.scalars(vehicle_query.order_by(Vehicle.id)).all()
    if not vehicles:
        return []

    expiry = dict(db.execute(document_limits()).all())
    policy = _physical_policy(db)
    resource_range_start = range_start - timedelta(minutes=_travel_minutes(policy, "before"))
    resource_range_end = range_end + timedelta(minutes=_travel_minutes(policy, "after"))
    calendar = InstructorCalendar(db, resource_range_start, resource_range_end, instructor_id)
    reservations = Reservations(db, resource_range_start, resource_range_end, student_id, omit_booking_id)
    instructor_ids: list[int | None] = list(calendar.instructors)
    if kind == "test" and instructor_id is None:
        instructor_ids = [None]
    elif preferred_instructor_id in instructor_ids:
        instructor_ids.sort(key=lambda item: item != preferred_instructor_id)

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
    preferences = SlotPreferences(db, student_id, preferred_windows)
    preferred_windows = preferences.windows
    preferred_slots: list[AvailabilitySlot] = []
    slots: list[AvailabilitySlot] = []
    instructor_ids = [i for i in instructor_ids if i not in policy.emergency_instructor_ids]
    vehicles = [v for v in vehicles if v.id not in policy.emergency_vehicle_ids]
    current_day = local_start
    while current_day <= local_end:
        if student_id is not None and kind in ("test", "practical"):
            try:
                _validate_student(db, student_id, kind, category, datetime.combine(current_day, time.min, tzinfo=zone))
            except HTTPException as exc:
                if exc.status_code not in (403, 409):
                    raise
                current_day += timedelta(days=1)
                continue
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
            else [(policy.opens, policy.closes)]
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
                capacity = seat_capacity(category, kind, slot_start, slot_end)
                teaching_resource_end = slot_start + (slot_end - slot_start) * capacity + timedelta(minutes=max(0, capacity - 1) * policy.turnaround_minutes)
                if teaching_resource_end > local_close.astimezone(UTC):
                    continue
                resource_start = slot_start - timedelta(minutes=_travel_minutes(policy, "before"))
                resource_end = teaching_resource_end + timedelta(minutes=_travel_minutes(policy, "after"))
                occupied = reservations.overlaps(slot_start, slot_end)
                if student_id is not None and (
                    any(row.student_id == student_id for row in occupied)
                    or any(a < slot_end and b > slot_start for a, b in reservations.other_sessions)
                ):
                    continue
                resource_occupied = reservations.overlaps(resource_start, resource_end)
                busy_instructors = {row.instructor_id for row in resource_occupied}
                busy_vehicles = {row.vehicle_id for row in resource_occupied}
                preferred_time = matches_preferred_time(preferred_windows, slot_start, slot_end, zone)
                if preferred_windows and not preferred_time and len(slots) >= MAX_AVAILABILITY_RESULTS:
                    continue
                for assigned_instructor in instructor_ids:
                    if assigned_instructor is not None and (
                        assigned_instructor in busy_instructors
                        or not calendar.eligible(assigned_instructor, category, resource_start, resource_end)
                    ):
                        continue
                    for vehicle in vehicles:
                        if vehicle.id in busy_vehicles or expiry.get(vehicle.id, date.max) < last_day(resource_end):
                            continue
                        mismatches = preferences.mismatches(vehicle.id, assigned_instructor, preferred_time)
                        results = preferred_slots if not mismatches else slots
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
                                preference_mismatches=mismatches,
                                preferred_instructor=(
                                    assigned_instructor is not None
                                    and assigned_instructor == preferred_instructor_id
                                ),
                            )
                        )
                        if len(preferred_slots) >= MAX_AVAILABILITY_RESULTS:
                            return preferred_slots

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
        if request.student_id is None:
            raise HTTPException(422, "Choose a learner to join the waitlist.")
        student_id = request.student_id
    else:
        raise HTTPException(403, "This account cannot join the waitlist.")
    if request.student_id is not None and student_id != request.student_id:
        raise HTTPException(403, "You can only join the waitlist for yourself.")
    zone = _timezone(settings_for(db)["timezone_name"])
    if request.date_to < datetime.now(zone).date():
        raise HTTPException(422, "Choose a current or future date.")
    _validate_student(db, student_id, request.kind, request.category,
                      datetime.combine(request.date_from, time.min, tzinfo=zone), lock=True)
    if request.preferred_instructor_id is not None:
        _, Instructor = _external_models()
        coach = db.get(Instructor, request.preferred_instructor_id)
        if not coach or not coach.active or request.category not in coach.categories:
            raise HTTPException(422, "Choose an active instructor qualified for the category.")
    existing = db.scalar(
        select(WaitlistEntry)
        .where(
            WaitlistEntry.student_id == student_id,
            WaitlistEntry.category == request.category,
            WaitlistEntry.kind == request.kind,
            WaitlistEntry.status.in_(("waiting", "offered")),
            WaitlistEntry.date_from == request.date_from,
            WaitlistEntry.date_to == request.date_to,
            # An open offer stores the assigned instructor even when the
            # original request allowed any instructor. Retrying must find it.
            or_(
                WaitlistEntry.preferred_instructor_id == request.preferred_instructor_id,
                (WaitlistEntry.status == "offered") & (request.preferred_instructor_id is None),
            ),
            WaitlistEntry.route_id == request.route_id,
        )
        .order_by(WaitlistEntry.created_at, WaitlistEntry.id)
        .limit(1)
    )
    if existing is not None:
        return existing
    if request.route_id is not None:
        _route_service()(
            db, request.route_id, request.category, request.pickup, request.dropoff,
            minutes=duration_for(db, request.kind, request.category),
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
    had_offer = entry.status == "offered"
    entry.status = "cancelled"
    db.flush()
    if had_offer and entry.offered_start_at and entry.offered_end_at and entry.offered_vehicle_id:
        _offer_waitlist(db, ReleasedSlot(
            entry.student_id, entry.category, entry.kind, entry.preferred_instructor_id,
            entry.offered_vehicle_id, entry.offered_start_at, entry.offered_end_at,
        ))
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
    preferences, preferred_time = _matching_preferences(
        db, entry.student_id, _aware(entry.offered_start_at), _aware(entry.offered_end_at)
    )
    mismatches = preferences.mismatches(
        vehicle_id, entry.preferred_instructor_id, preferred_time
    )
    if mismatches:
        raise HTTPException(
            409,
            "This waitlist offer no longer matches the learner's preferences: "
            + ", ".join(mismatches)
            + ".",
        )
    booking = create_booking(
        db,
        actor,
        BookingCreate(
            category=entry.category,
            kind=entry.kind,
            refresher=_is_refresher(entry.category, _aware(entry.offered_start_at), _aware(entry.offered_end_at)),
            start_at=_aware(entry.offered_start_at),
            end_at=_aware(entry.offered_end_at),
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


def record_journey_update(
    db: Session,
    booking: Booking,
    actor: Account,
    request: BookingJourneyUpdate,
) -> Booking:
    """Advance the pickup/teaching journey and persist any supplied location once."""
    if actor.role not in ("instructor", "manager", "staff"):
        raise HTTPException(403, "Only the assigned instructor or staff may update a lesson journey.")
    if actor.role == "instructor" and booking.instructor_id != actor.id:
        raise HTTPException(403, "Instructors can only update their assigned sessions.")
    if booking.kind not in ("trial", "practical"):
        raise HTTPException(409, "Journey tracking is only available for teaching sessions.")

    transitions = {
        "scheduled": "en_route",
        "en_route": "arrived",
        "arrived": "in_progress",
        "in_progress": "completed",
    }
    if transitions.get(booking.journey_state) != request.state:
        raise HTTPException(409, "That lesson journey transition is not allowed.")
    if request.state in ("en_route", "arrived"):
        zone = _timezone(settings_for(db)["timezone_name"])
        now = datetime.now(UTC)
        if (booking.status != "confirmed" or now >= booking.end_at
                or now.astimezone(zone).date() != booking.start_at.astimezone(zone).date()):
            raise HTTPException(409, "Pickup updates require a current lesson on its scheduled day.")
    if request.state == "in_progress":
        update_status(db, booking, actor, BookingStatusUpdate(status="attended"))
    elif request.state == "completed":
        update_status(db, booking, actor, BookingStatusUpdate(status="completed"))
    else:
        booking.journey_state = request.state
        db.flush()

    event = BookingJourneyEvent(
        booking_id=booking.id,
        actor_id=actor.id,
        event_type=request.state,
        latitude=request.latitude,
        longitude=request.longitude,
        note=request.note,
    )
    db.add(event)
    _event(
        db,
        f"lesson.journey.{request.state}",
        booking,
    )
    db.flush()
    return booking


def correct_teaching_times(
    db: Session,
    booking: Booking,
    actor: Account,
    request: TeachingTimeCorrection,
) -> Booking:
    """Apply an authorized, audited correction without repeating billing settlement."""
    if actor.role not in ("manager", "staff"):
        raise HTTPException(403, "Only staff may correct actual teaching times.")
    if booking.status != "completed":
        raise HTTPException(409, "Only completed lessons have correctable teaching times.")
    if request.actual_teaching_ended_at > datetime.now(UTC):
        raise HTTPException(409, "Actual teaching times cannot be in the future.")
    previous = {
        "actual_teaching_started_at": (
            booking.actual_teaching_started_at.isoformat()
            if booking.actual_teaching_started_at
            else None
        ),
        "actual_teaching_ended_at": (
            booking.actual_teaching_ended_at.isoformat()
            if booking.actual_teaching_ended_at
            else None
        ),
    }
    booking.actual_teaching_started_at = request.actual_teaching_started_at
    booking.actual_teaching_ended_at = request.actual_teaching_ended_at
    _teaching_service()(db, booking, actor_id=actor.id, replace=True)
    _event(
        db,
        "lesson.teaching_times_corrected",
        booking,
        previous=previous,
        actual_teaching_started_at=request.actual_teaching_started_at.isoformat(),
        actual_teaching_ended_at=request.actual_teaching_ended_at.isoformat(),
        reason=request.reason,
        actor_id=actor.id,
    )
    db.flush()
    return booking


def reallocate_bookings(
    db: Session, actor: Account, request: BookingReallocationBatch
) -> list[Booking]:
    """Validate and apply a staff-only batch of future resource/time replacements atomically."""
    if actor.role not in ("manager", "staff"):
        raise HTTPException(403, "Only staff may reallocate bookings.")
    requested = {item.booking_id: item for item in request.bookings}
    rows = db.scalars(
        select(Booking)
        .where(Booking.id.in_(requested))
        .order_by(Booking.id)
        .with_for_update()
    ).all()
    if len(rows) != len(requested):
        raise HTTPException(404, "One or more bookings were not found.")
    if any(row.status != "confirmed" for row in rows):
        raise HTTPException(409, "Only confirmed future bookings can be reallocated.")
    now = datetime.now(UTC)
    if any(row.start_at.astimezone(UTC) <= now for row in rows):
        raise HTTPException(409, "Only future bookings can be reallocated.")

    for row in rows:
        revoke_home_approvals_for_booking(db, row)
    released = [ReleasedSlot.from_booking(row) for row in rows]
    original = {
        row.id: {
            "status": row.status,
            "start_at": row.start_at,
            "end_at": row.end_at,
            "instructor_id": row.instructor_id,
            "vehicle_id": row.vehicle_id,
        }
        for row in rows
    }
    reservations = {r.session_id: r for r in db.scalars(
        select(PhysicalReservation).where(PhysicalReservation.session_id.in_(
            {b.session_id or b.id for b in rows}
        )).order_by(PhysicalReservation.session_id).with_for_update()
    )}
    session_anchors = {
        key: reservations[key].teaching_start_at or db.scalar(select(func.min(Booking.start_at)).where(
            func.coalesce(Booking.session_id, Booking.id) == key
        ))
        for key in reservations
    }
    for reservation in reservations.values():
        reservation.active = False
    # Hide the batch's previous reservations in this transaction so assignments
    # can be checked against unaffected bookings, then checked pairwise below.
    for row in rows:
        row.status = "cancelled"
    db.flush()

    for row in rows:
        change = requested[row.id]
        start_at = change.start_at or row.start_at
        end_at = change.end_at or row.end_at
        instructor_id = (
            change.instructor_id
            if change.instructor_id is not None
            else row.instructor_id
        )
        reservation = reservations.get(row.session_id or row.id)
        shift = _aware(start_at) - _aware(row.start_at)
        session_key = row.session_id or row.id
        anchor = _aware(session_anchors[session_key]) + shift if reservation else start_at
        # The physical start is on the timetable grid. Later turns need not be.
        _validate_window(anchor, anchor + (end_at - start_at), row.kind, db, row.category,
                         _is_refresher(row.category, row.start_at, row.end_at))
        resource_start = _aware(reservation.start_at) + shift if reservation else (
            start_at - timedelta(minutes=_travel_minutes(_physical_policy(db), "before"))
        )
        resource_end = _aware(reservation.end_at) + shift if reservation else (
            end_at + timedelta(minutes=_travel_minutes(_physical_policy(db), "after"))
        )
        teaching_end = resource_end - timedelta(minutes=_travel_minutes(_physical_policy(db), "after"))
        _check_physical_window(db, anchor, teaching_end, row.category)
        vehicle_id, instructor_id = _validate_resources(
            db,
            kind=row.kind,
            category=row.category,
            student_id=row.student_id,
            instructor_id=instructor_id,
            vehicle_id=change.vehicle_id,
            route_id=row.route_id,
            pickup=row.pickup,
            dropoff=row.dropoff,
            start_at=start_at,
            end_at=end_at,
            omit_booking_id=row.id,
            physical_start_at=resource_start,
            physical_end_at=resource_end,
        )
        row.start_at = start_at
        row.end_at = end_at
        row.instructor_id = instructor_id
        row.vehicle_id = vehicle_id
        row.journey_state = "scheduled"

    sessions: dict[int, list[Booking]] = {}
    for row in rows:
        sessions.setdefault(row.session_id or row.id, []).append(row)
    for key, seats in sessions.items():
        shared = db.scalar(select(func.count(Booking.id)).where(
            func.coalesce(Booking.session_id, Booking.id) == key,
            Booking.id.not_in([seat.id for seat in seats]),
            Booking.status.in_(ACTIVE_STATUSES),
        ))
        moved = {(_aware(r.start_at) - _aware(original[r.id]["start_at"]), r.instructor_id, r.vehicle_id) for r in seats}
        if shared or len(moved) > 1:
            raise HTTPException(409, "Every seat of a shared lesson must be reallocated together to the same time, coach and vehicle.")

        reservation = reservations.get(key)
        if reservation:
            shift, coach, vehicle = moved.pop()
            reservation.start_at = _aware(reservation.start_at) + shift
            reservation.end_at = _aware(reservation.end_at) + shift
            anchor = _aware(session_anchors[key]) + shift
            reservation.teaching_start_at = anchor
            teaching_end = reservation.end_at - timedelta(
                minutes=_travel_minutes(_physical_policy(db), "after")
            )
            _check_physical_window(db, anchor, teaching_end, seats[0].category)
            if _physical_conflict(db, reservation.start_at, reservation.end_at, coach, vehicle, key):
                raise HTTPException(409, "Replacement conflicts with an existing session.")
            reservation.instructor_id = coach
            reservation.vehicle_id = vehicle
            reservation.active = True
            # Make this full window visible to the next session in the batch.
            db.flush()

    for index, left in enumerate(rows):
        for right in rows[index + 1 :]:
            if (left.session_id or left.id) == (right.session_id or right.id):
                continue
            overlaps = left.start_at < right.end_at and left.end_at > right.start_at
            same_resource = (
                left.student_id == right.student_id
                or left.instructor_id == right.instructor_id
                or left.vehicle_id == right.vehicle_id
            )
            if overlaps and same_resource:
                raise HTTPException(409, "The reallocation batch contains overlapping resource assignments.")

    for row in rows:
        row.status = original[row.id]["status"]
    db.flush()
    for row in rows:
        _event(
            db,
            "booking.reallocated",
            row,
            previous={
                key: value.isoformat() if isinstance(value, datetime) else value
                for key, value in original[row.id].items()
            },
            start_at=row.start_at.isoformat(),
            end_at=row.end_at.isoformat(),
            instructor_id=row.instructor_id,
            vehicle_id=row.vehicle_id,
        )
        if row.student_id:
            notify_student(
                db,
                row.student_id,
                "lesson_rescheduled",
                "Lesson allocation updated",
                f"Your lesson on {row.start_at.isoformat()} has updated resources or timing.",
            )
    db.flush()
    for slot in released:
        _offer_waitlist(db, slot)
    return rows


def capacity_report(
    db: Session,
    *,
    category: str,
    kind: str,
    range_start: datetime,
    range_end: datetime,
    refresher: bool = False,
) -> list[dict]:
    """Summarize real compatible capacity, confirmed usage and FIFO wait demand per slot."""
    if range_start.tzinfo is None or range_end.tzinfo is None or range_end <= range_start:
        raise HTTPException(422, "A valid timezone-aware search window is required.")
    if range_end - range_start > timedelta(days=MAX_AVAILABILITY_DAYS):
        raise HTTPException(422, "Capacity can be requested for at most 31 days.")
    duration = duration_for(db, kind, category, refresher)
    settings = settings_for(db)
    zone = _timezone(settings["timezone_name"])
    range_start_utc, range_end_utc = range_start.astimezone(UTC), range_end.astimezone(UTC)
    local_start, local_end = range_start.astimezone(zone).date(), range_end.astimezone(zone).date()
    schedules = db.scalars(
        select(RecurringSchedule).where(RecurringSchedule.active.is_(True))
    ).all()
    Vehicle, _ = _external_models()
    vehicles = db.scalars(
        select(Vehicle).where(eligible_vehicle(range_start), Vehicle.category == category)
    ).all()
    expiry = dict(db.execute(document_limits()).all())
    policy = _physical_policy(db)
    resource_range_start = range_start - timedelta(minutes=_travel_minutes(policy, "before"))
    resource_range_end = range_end + timedelta(minutes=_travel_minutes(policy, "after"))
    calendar = InstructorCalendar(db, resource_range_start, resource_range_end)
    reservations = Reservations(db, resource_range_start, resource_range_end)
    active_waitlist = db.execute(
        select(WaitlistEntry, Account.preferred_windows)
        .join(Account, Account.id == WaitlistEntry.student_id)
        .where(
            WaitlistEntry.category == category,
            WaitlistEntry.kind == kind,
            WaitlistEntry.status.in_(("waiting", "offered")),
            WaitlistEntry.date_from <= local_end,
            WaitlistEntry.date_to >= local_start,
        )
    ).all()

    periods: list[dict] = []
    current_day = local_start
    now = datetime.now(UTC)
    earliest = now + timedelta(minutes=settings["minimum_notice_minutes"])
    latest = now + timedelta(days=settings["booking_horizon_days"])
    while current_day <= local_end:
        day_schedules = [
            row for row in schedules
            if row.weekday == current_day.weekday()
            and row.category in (None, category)
        ]
        if schedules and not day_schedules:
            current_day += timedelta(days=1)
            continue
        windows = (
            [(row.start_time, row.end_time) for row in day_schedules]
            if day_schedules
            else [(policy.opens, policy.closes)]
        )
        for opens, closes in windows:
            cursor = datetime.combine(current_day, opens, tzinfo=zone)
            closing = datetime.combine(current_day, closes, tzinfo=zone)
            while cursor + timedelta(minutes=duration) <= closing:
                local_end_at = cursor + timedelta(minutes=duration)
                start_at, end_at = cursor.astimezone(UTC), local_end_at.astimezone(UTC)
                cursor += timedelta(minutes=settings["slot_step_minutes"])
                if (
                    start_at < range_start_utc
                    or end_at > range_end_utc
                    or not earliest <= start_at <= latest
                ):
                    continue

                resource_start = start_at - timedelta(minutes=_travel_minutes(policy, "before"))
                resource_end = end_at + timedelta(minutes=_travel_minutes(policy, "after"))
                compatible_vehicles = [v for v in vehicles if expiry.get(v.id, date.max) >= last_day(resource_end)]
                occupied = reservations.overlaps(resource_start, resource_end)
                busy_vehicles = {row.vehicle_id for row in occupied}
                compatible_capacity = len(compatible_vehicles)
                available_capacity = sum(v.id not in busy_vehicles for v in compatible_vehicles)
                if kind in ("trial", "practical"):
                    instructors = {
                        uid for uid in calendar.instructors
                        if calendar.eligible(uid, category, resource_start, resource_end)
                    }
                    busy_instructors = {row.instructor_id for row in occupied}
                    compatible_capacity = min(compatible_capacity, len(instructors))
                    available_capacity = min(available_capacity, len(instructors - busy_instructors))
                confirmed = sum(row.category == category and row.kind == kind for row in occupied)
                waiting = offered = 0
                for entry, preferred_windows in active_waitlist:
                    if not entry.date_from <= current_day <= entry.date_to:
                        continue
                    if entry.status == "offered":
                        if entry.offered_start_at == start_at:
                            offered += 1
                    elif preferred_windows and not matches_preferred_time(
                        preferred_windows, start_at, end_at, zone
                    ):
                        continue
                    else:
                        waiting += 1
                unresolved = max(0, waiting + offered - available_capacity)
                periods.append(
                    {
                        "start_at": start_at,
                        "end_at": end_at,
                        "category": category,
                        "kind": kind,
                        "compatible_capacity": compatible_capacity,
                        "confirmed_allocations": confirmed,
                        "available_capacity": available_capacity,
                        "waiting_requests": waiting,
                        "offered_requests": offered,
                        "utilization": (
                            min(1.0, confirmed / compatible_capacity)
                            if compatible_capacity
                            else 0.0
                        ),
                        "unresolved_demand": unresolved,
                    }
                )
        current_day += timedelta(days=1)
    return periods


def commit_or_conflict(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409, "That resource was booked by another request."
        ) from exc
