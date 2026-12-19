"""Isolated peak-allocation, preference, waitlist, and contention contracts."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from threading import Barrier
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select, true
from sqlalchemy.orm import Session, sessionmaker

from app.modules.courses.models import CourseEnrolment  # noqa: F401 - resolves the special-session FK type
from app.modules.fleet.models import Vehicle
from app.modules.identity.models import OperationsAccount
from app.modules.instructors.models import (
    Instructor,
    InstructorAvailabilityBlock,
    InstructorMatchingProfile,
    InstructorShift,
    StudentMatchingPreference,
    VehicleTransmission,
)
from app.modules.scheduling import service
from app.modules.scheduling.models import Booking, WaitlistEntry
from app.modules.scheduling.physical import PhysicalReservation
from app.modules.scheduling.special import SpecialSession
from app.modules.scheduling.schemas import (
    BookingCreate,
    BookingStatusUpdate,
    SessionJoin,
)

SCHOOL = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def peak_db(tmp_path, monkeypatch):
    database = tmp_path / "peakops.sqlite"
    engine = create_engine(
        f"sqlite:///{database}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )
    models = (
        OperationsAccount,
        Instructor,
        InstructorShift,
        InstructorAvailabilityBlock,
        Vehicle,
        InstructorMatchingProfile,
        VehicleTransmission,
        StudentMatchingPreference,
        Booking,
        PhysicalReservation,
        SpecialSession,
        WaitlistEntry,
    )
    for model in models:
        model.__table__.create(engine)
    factory = sessionmaker(engine, expire_on_commit=False)

    policy = SimpleNamespace(
        car_minutes=45,
        scooter_minutes=30,
        refresher_minutes=60,
        car_capacity=3,
        scooter_capacity=1,
        turnaround_minutes=5,
        cancellation_minutes=180,
        travel_before_minutes=10,
        travel_after_minutes=15,
        emergency_vehicle_ids=[],
        emergency_instructor_ids=[],
        opens=time(6),
        closes=time(20),
    )
    monkeypatch.setattr(service, "_physical_policy", lambda _db: policy)
    monkeypatch.setattr(service, "settings_for", lambda _db: service.DEFAULT_SETTINGS)
    monkeypatch.setattr(service, "_validate_window", lambda *args, **kwargs: None)
    monkeypatch.setattr(service, "_check_physical_window", lambda *args, **kwargs: None)
    monkeypatch.setattr(service, "_validate_student", lambda *args, **kwargs: None)
    monkeypatch.setattr(service, "_guard_provisional", lambda *args, **kwargs: None)
    monkeypatch.setattr(service, "_route_service", lambda: lambda *args, **kwargs: None)
    monkeypatch.setattr(service, "_credit_service", lambda: (lambda *args, **kwargs: None, lambda *args, **kwargs: None))
    monkeypatch.setattr(service, "_teaching_service", lambda: lambda *args, **kwargs: None)
    monkeypatch.setattr(service, "notify_student", lambda *args, **kwargs: None)
    monkeypatch.setattr(service, "_event", lambda *args, **kwargs: None)
    monkeypatch.setattr(service, "eligible_vehicle", lambda *_args: true())

    with factory.begin() as db:
        db.add_all([
            OperationsAccount(id=student_id, name=f"Learner {student_id}", role="student", active=True)
            for student_id in range(1, 9)
        ])
        db.add(OperationsAccount(id=100, name="Office", role="manager", active=True))
        for instructor_id in (10, 11):
            db.add(OperationsAccount(
                id=instructor_id, name=f"Coach {instructor_id}", role="instructor", active=True
            ))
            db.add(Instructor(
                id=instructor_id,
                qualifications="Qualified",
                categories=["four_wheeler"],
                weekdays=list(range(7)),
                opens="00:00",
                closes="23:59",
                leave=[],
                active=True,
            ))
        db.add_all([
            Vehicle(id=20, plate="PEAK-M", category="four_wheeler", active=True),
            Vehicle(id=21, plate="PEAK-A", category="four_wheeler", active=True),
        ])
        db.add_all([
            VehicleTransmission(vehicle_id=20, transmission="manual"),
            VehicleTransmission(vehicle_id=21, transmission="automatic"),
            InstructorMatchingProfile(instructor_id=10, woman=False),
            InstructorMatchingProfile(instructor_id=11, woman=True),
        ])

    with factory() as db:
        yield db, factory
    engine.dispose()


def monday_morning():
    today = datetime.now(SCHOOL).date()
    days_until_monday = (7 - today.weekday()) % 7 or 7
    target = today + timedelta(days=days_until_monday)
    return datetime.combine(target, time(9), tzinfo=SCHOOL).astimezone(UTC)


def booking_request(student_id, start_at, **changes):
    values = {
        "student_id": student_id,
        "category": "four_wheeler",
        "kind": "practical",
        "route_id": 1,
        "start_at": start_at,
        "end_at": start_at + timedelta(minutes=45),
        "pickup": "School",
        "dropoff": "Campus",
    }
    values.update(changes)
    return BookingCreate(**values)


def test_peak_allocator_deterministically_fills_shared_turns_and_checks_attendance(peak_db, monkeypatch):
    db, _factory = peak_db
    start = monday_morning()
    db.add(StudentMatchingPreference(
        student_id=1,
        transmission="automatic",
        woman_instructor=True,
        windows=[{"weekday": start.astimezone(SCHOOL).weekday(), "opens": "09:00", "closes": "12:00"}],
    ))
    db.flush()

    first = service.create_booking(
        db, db.get(OperationsAccount, 1), booking_request(1, start)
    )
    assert (first.instructor_id, first.vehicle_id) == (11, 21)
    session_id = first.session_id

    second = service.create_booking(
        db, db.get(OperationsAccount, 2), booking_request(2, start)
    )
    third = service.create_booking(
        db, db.get(OperationsAccount, 3), booking_request(3, start)
    )
    assert [row.start_at for row in (first, second, third)] == [
        start,
        start + timedelta(minutes=50),
        start + timedelta(minutes=100),
    ]
    assert {row.session_id for row in (first, second, third)} == {session_id}
    reservation = db.get(PhysicalReservation, session_id)
    assert service._aware(reservation.start_at) == start - timedelta(minutes=10)
    assert service._aware(reservation.end_at) == start + timedelta(minutes=160)

    # Filling the first compatible car/coach pair creates the next peak session
    # using the next deterministic compatible pair.
    fourth = service.create_booking(
        db, db.get(OperationsAccount, 4), booking_request(4, start)
    )
    assert (fourth.instructor_id, fourth.vehicle_id) == (10, 20)
    assert fourth.session_id != session_id

    class Clock(datetime):
        calls = 0

        @classmethod
        def now(cls, tz=None):
            cls.calls += 1
            value = start + timedelta(hours=5, seconds=cls.calls)
            return value.astimezone(tz) if tz else value.replace(tzinfo=None)

    monkeypatch.setattr(service, "datetime", Clock)
    staff = db.get(OperationsAccount, 100)
    for row in (first, second, third):
        service.update_status(db, row, staff, BookingStatusUpdate(status="attended"))
        service.update_status(db, row, staff, BookingStatusUpdate(status="completed"))
        db.flush()
        assert db.get(PhysicalReservation, session_id).active is (row is not third)


def test_waitlist_skips_incompatible_preferences_and_rechecks_at_acceptance(peak_db):
    db, _factory = peak_db
    start = monday_morning()
    day = start.astimezone(SCHOOL).date()
    db.add_all([
        StudentMatchingPreference(student_id=4, transmission="manual"),
        StudentMatchingPreference(student_id=5, transmission="automatic"),
        WaitlistEntry(
            student_id=4, category="four_wheeler", kind="practical",
            date_from=day, date_to=day, route_id=1, pickup="School", dropoff="Campus",
            status="waiting", created_at=datetime(2026, 1, 1, tzinfo=UTC),
        ),
        WaitlistEntry(
            student_id=5, category="four_wheeler", kind="practical",
            date_from=day, date_to=day, route_id=1, pickup="School", dropoff="Campus",
            status="waiting", created_at=datetime(2026, 1, 2, tzinfo=UTC),
        ),
    ])
    db.flush()
    released = service.ReleasedSlot(
        student_id=8,
        category="four_wheeler",
        kind="practical",
        instructor_id=11,
        vehicle_id=21,
        start_at=start,
        end_at=start + timedelta(minutes=45),
    )

    service._offer_waitlist(db, released)
    entries = db.scalars(select(WaitlistEntry).order_by(WaitlistEntry.student_id)).all()
    assert [entry.status for entry in entries] == ["waiting", "offered"]
    offered = entries[1]
    assert offered.preferred_instructor_id == 11
    assert service._aware(offered.offered_start_at) == start

    # A preference changed after the invitation was issued is checked again.
    db.get(StudentMatchingPreference, 5).transmission = "manual"
    db.flush()
    with pytest.raises(HTTPException, match="preferences") as mismatch:
        service.accept_waitlist_offer(
            db, offered, db.get(OperationsAccount, 5), offered.offered_vehicle_id
        )
    assert mismatch.value.status_code == 409
    assert offered.status == "offered"

    db.get(StudentMatchingPreference, 5).transmission = "automatic"
    db.flush()
    accepted = service.accept_waitlist_offer(
        db, offered, db.get(OperationsAccount, 5), offered.offered_vehicle_id
    )
    assert accepted.student_id == 5
    assert accepted.start_at == start
    assert offered.status == "booked"


def test_simultaneous_last_seat_claims_serialize_on_sqlite(peak_db):
    db, factory = peak_db
    start = monday_morning()
    with factory.begin() as setup:
        first = service.create_booking(
            setup, setup.get(OperationsAccount, 1), booking_request(1, start)
        )
        session_id = first.session_id

    contenders = (2, 3, 4, 5, 6)
    ready = Barrier(len(contenders), timeout=15)

    def claim(student_id):
        with factory.begin() as current:
            ready.wait()
            try:
                return service.join_session(
                    current,
                    SimpleNamespace(id=student_id, role="student"),
                    session_id,
                    SessionJoin(pickup="School", dropoff="Campus"),
                ).id
            except HTTPException as exc:
                assert exc.status_code == 409
                return None

    with ThreadPoolExecutor(max_workers=len(contenders)) as pool:
        results = list(pool.map(claim, contenders))

    assert sum(result is not None for result in results) == 2
    with factory() as check:
        seats = check.scalars(select(Booking).where(Booking.session_id == session_id)).all()
        assert len(seats) == 3
        assert len({row.start_at for row in seats}) == 3
        assert {service._aware(row.start_at) for row in seats} == {
            start,
            start + timedelta(minutes=50),
            start + timedelta(minutes=100),
        }


def test_simultaneous_automatic_peak_allocations_share_one_deterministic_session(peak_db):
    _db, factory = peak_db
    start = monday_morning()
    students = (1, 2, 3, 4, 5, 6, 7)
    ready = Barrier(len(students), timeout=15)

    def allocate(student_id):
        with factory.begin() as current:
            ready.wait()
            try:
                return service.create_booking(
                    current,
                    SimpleNamespace(id=student_id, role="student"),
                    booking_request(student_id, start),
                ).id
            except HTTPException as exc:
                assert exc.status_code == 409
                return None

    with ThreadPoolExecutor(max_workers=len(students)) as pool:
        results = list(pool.map(allocate, students))

    assert sum(result is not None for result in results) == 6
    with factory() as check:
        allocated_ids = [ident for ident in results if ident is not None]
        bookings = check.scalars(
            select(Booking).where(Booking.id.in_(allocated_ids))
        ).all()
        assert len(bookings) == 6
        assert len({row.session_id for row in bookings}) == 2
        assert {(row.instructor_id, row.vehicle_id) for row in bookings} == {(10, 20), (11, 21)}
        sessions = {row.session_id for row in bookings}
        assert all(sum(row.session_id == session for row in bookings) == 3 for session in sessions)
        assert all(
            {service._aware(row.start_at) for row in bookings if row.session_id == session}
            == {
                start,
                start + timedelta(minutes=50),
                start + timedelta(minutes=100),
            }
            for session in sessions
        )
