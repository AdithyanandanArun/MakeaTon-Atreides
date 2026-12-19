"""Focused contract and lifecycle tests for scheduling."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

from app.db.base import Base
from app.modules.courses import models as course_models  # noqa: F401
from app.modules.billing import models as billing_models  # noqa: F401
from app.modules.notifications import models as notification_models  # noqa: F401
from app.modules.fleet.models import Vehicle  # register external foreign-key targets
from app.modules.identity.models import OperationsAccount as Account
from app.modules.instructors.models import Instructor
from app.modules.routes.models import Route
from app.modules.scheduling import service
from app.modules.scheduling.api import router
from app.modules.scheduling.models import Booking
from app.modules.scheduling.schemas import BookingCreate, BookingStatusUpdate
from app.modules.students.models import Student


def test_postgres_booking_constraints_protect_all_resources_with_adjacent_ranges():
    ddl = str(CreateTable(Booking.__table__).compile(dialect=postgresql.dialect()))
    assert ddl.count("EXCLUDE USING gist") == 3
    assert ddl.count("tstzrange(start_at, end_at, '[)')") == 3
    assert "student_id IS NOT NULL" in ddl
    assert "instructor_id IS NOT NULL" in ddl
    # The [) range is half-open: a lesson ending at 10:00 does not overlap
    # another beginning at 10:00, while all three resource ids are guarded.


def test_booking_input_requires_aware_times_and_a_positive_range():
    now = datetime.now(UTC).replace(microsecond=0)
    common = {
        "category": "two_wheeler",
        "kind": "practical",
        "instructor_id": 3,
        "route_id": 7,
    }
    with pytest.raises(ValidationError):
        BookingCreate(
            **common,
            start_at=now.replace(tzinfo=None),
            end_at=now + timedelta(hours=1),
        )
    with pytest.raises(ValidationError):
        BookingCreate(**common, start_at=now, end_at=now)


def test_status_settlement_is_after_transition_and_exactly_once(monkeypatch):
    booking = SimpleNamespace(
        id=91,
        status="confirmed",
        kind="practical",
        student_id=14,
        instructor_id=22,
        category="two_wheeler",
        start_at=datetime.now(UTC),
        end_at=datetime.now(UTC) + timedelta(hours=1),
        note=None,
    )
    actor = SimpleNamespace(id=22, role="instructor")
    flush_count = []
    settlement_statuses = []
    event_types = []

    class FakeSession:
        def flush(self):
            flush_count.append(True)

    def settle_credit(_db, current_booking):
        settlement_statuses.append(current_booking.status)

    monkeypatch.setattr(service, "_credit_service", lambda: (lambda *_: None, settle_credit))
    monkeypatch.setattr(service, "_teaching_service", lambda: lambda *_a, **_kw: None)
    monkeypatch.setattr(
        service,
        "_event",
        lambda _db, event_type, *_args, **_kwargs: event_types.append(event_type),
    )
    db = FakeSession()

    service.update_status(db, booking, actor, BookingStatusUpdate(status="attended"))
    service.update_status(db, booking, actor, BookingStatusUpdate(status="completed"))
    service.update_status(db, booking, actor, BookingStatusUpdate(status="completed"))

    assert settlement_statuses == ["completed"]
    assert event_types == ["lesson.attended", "lesson.completed"]
    assert len(flush_count) == 4


def test_no_show_settles_after_status_change(monkeypatch):
    booking = SimpleNamespace(
        id=92,
        status="confirmed",
        kind="practical",
        student_id=14,
        instructor_id=22,
        category="two_wheeler",
        start_at=datetime.now(UTC),
        end_at=datetime.now(UTC) + timedelta(hours=1),
        note=None,
    )
    actor = SimpleNamespace(id=22, role="instructor")
    settled = []
    monkeypatch.setattr(
        service,
        "_credit_service",
        lambda: (lambda *_: None, lambda _db, row: settled.append(row.status)),
    )
    monkeypatch.setattr(service, "_event", lambda *_args, **_kwargs: None)

    service.update_status(SimpleNamespace(flush=lambda: None), booking, actor,
                          BookingStatusUpdate(status="no_show"))

    assert settled == ["no_show"]


def test_scheduling_router_exposes_booking_availability_and_timetable_contracts():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    paths = app.openapi()["paths"]
    assert "/api/v1/scheduling/availability" in paths
    assert "/api/v1/scheduling/bookings" in paths
    assert "/api/v1/scheduling/bookings/{booking_id}/status" in paths
    assert "/api/v1/scheduling/timetable" in paths
    assert "/api/v1/scheduling/waitlist" in paths


@pytest.fixture
def isolated_postgres():
    """Opt-in only; creates and removes a private schema in a dedicated *_test DB."""
    database_url = os.environ.get("SCHEDULING_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set SCHEDULING_TEST_DATABASE_URL to run PostgreSQL concurrency tests.")
    parsed = make_url(database_url)
    if not parsed.database or not parsed.database.endswith("_test"):
        pytest.fail("SCHEDULING_TEST_DATABASE_URL must point to a database ending in _test.")

    schema = f"scheduling_test_{uuid4().hex}"
    admin_engine = create_engine(database_url, pool_pre_ping=True)
    with admin_engine.begin() as connection:
        has_gist = connection.scalar(
            text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'btree_gist')")
        )
        if not has_gist:
            admin_engine.dispose()
            pytest.skip("Install btree_gist in the dedicated test database before running.")
        connection.exec_driver_sql(f'CREATE SCHEMA "{schema}"')

    engine = create_engine(
        database_url,
        pool_pre_ping=True,
        connect_args={"options": f"-csearch_path={schema},public"},
    )
    try:
        Base.metadata.create_all(engine, checkfirst=False)
        yield engine
    finally:
        engine.dispose()
        with admin_engine.begin() as connection:
            connection.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin_engine.dispose()


def _seed_scheduling_data(db: Session, *, extra_resources: int = 1):
    student_ids = []
    instructor_ids = []
    for index in range(extra_resources):
        student_account = Account(name=f"Student {index}", role="student", active=True)
        instructor_account = Account(name=f"Instructor {index}", role="instructor", active=True)
        db.add_all([student_account, instructor_account])
        db.flush()
        db.add(Student(id=student_account.id, phone=f"555{student_account.id:07d}"))
        db.add(
            Instructor(
                id=instructor_account.id,
                qualifications="Training instructor",
                categories=["two_wheeler"],
                weekdays=list(range(7)),
                opens="00:00",
                closes="23:59",
                leave=[],
                active=True,
            )
        )
        student_ids.append(student_account.id)
        instructor_ids.append(instructor_account.id)
    manager = Account(name="Scheduling manager", role="manager", active=True)
    vehicle = Vehicle(category="two_wheeler", active=True, plate=f"TEST-{uuid4().hex[:8]}")
    route = Route(
        name="Test route",
        categories=["two_wheeler"],
        pickups=["School"],
        dropoffs=["Campus"],
        checkpoints=[],
        distance_km=1.0,
        duration_minutes=30,
        difficulty="beginner",
        active=True,
    )
    db.add_all([manager, vehicle, route])
    db.flush()
    return manager, student_ids, instructor_ids, vehicle, route


def test_postgres_adjacent_reservations_succeed_and_rollback_releases_slot(isolated_postgres):
    with Session(isolated_postgres) as db:
        _manager, students, instructors, vehicle, route = _seed_scheduling_data(db)
        start = datetime.now(UTC) + timedelta(days=1)
        start = start.replace(hour=6, minute=0, second=0, microsecond=0)
        db.add_all(
            [
                Booking(
                    student_id=students[0], instructor_id=instructors[0], vehicle_id=vehicle.id,
                    route_id=route.id, category="two_wheeler", start_at=start,
                    end_at=start + timedelta(minutes=30), status="confirmed", kind="practical",
                ),
                Booking(
                    student_id=students[0], instructor_id=instructors[0], vehicle_id=vehicle.id,
                    route_id=route.id, category="two_wheeler", start_at=start + timedelta(minutes=30),
                    end_at=start + timedelta(hours=1), status="confirmed", kind="practical",
                ),
            ]
        )
        db.commit()
        first_start = start + timedelta(hours=1)
        db.add(
            Booking(
                student_id=students[0], instructor_id=instructors[0], vehicle_id=vehicle.id,
                route_id=route.id, category="two_wheeler", start_at=first_start,
                end_at=first_start + timedelta(minutes=30), status="confirmed", kind="practical",
            )
        )
        db.flush()
        db.rollback()
        count = db.scalar(select(func.count(Booking.id)))
        assert count == 2


def test_postgres_simultaneous_bookings_for_same_vehicle_have_one_winner(
    isolated_postgres, monkeypatch
):
    from app.modules.licensing import service as licensing
    from app.modules.licensing.schemas import Eligibility
    monkeypatch.setattr(licensing, "practical_eligibility", lambda *a, **kw: Eligibility(eligible=True))
    setup = Session(isolated_postgres)
    manager, students, instructors, vehicle, route = _seed_scheduling_data(
        setup, extra_resources=2
    )
    manager_id = manager.id
    student_ids = list(students)
    instructor_ids = list(instructors)
    vehicle_id, route_id = vehicle.id, route.id
    from app.modules.billing.models import CreditAccount, CreditLot
    for sid in student_ids:
        account = CreditAccount(student_id=sid, category="two_wheeler")
        setup.add(account)
        setup.flush()
        setup.add(CreditLot(account_id=account.id, student_id=sid, category="two_wheeler",
                            original_credits=1, available_credits=1))
    setup.commit()
    setup.close()

    original_conflict = service._booking_conflict
    barrier = __import__("threading").Barrier(2)

    def synchronized_conflict(db, **kwargs):
        conflict = original_conflict(db, **kwargs)
        if kwargs.get("vehicle_id") == vehicle_id:
            barrier.wait(timeout=10)
        return conflict

    monkeypatch.setattr(service, "_booking_conflict", synchronized_conflict)
    start = datetime.now(UTC) + timedelta(days=2)
    start = start.replace(hour=6, minute=0, second=0, microsecond=0)
    actor = SimpleNamespace(id=manager_id, role="manager")

    def reserve(index):
        with Session(isolated_postgres) as db:
            request = BookingCreate(
                student_id=student_ids[index],
                instructor_id=instructor_ids[index],
                vehicle_id=vehicle_id,
                route_id=route_id,
                category="two_wheeler",
                kind="practical",
                start_at=start,
                end_at=start + timedelta(minutes=30),
                pickup="School",
                dropoff="Campus",
            )
            try:
                service.create_booking(db, actor, request)
                db.commit()
                return "confirmed"
            except HTTPException as error:
                db.rollback()
                return error.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(reserve, (0, 1)))
    assert sorted(outcomes, key=str) == [409, "confirmed"]
    with Session(isolated_postgres) as db:
        count = db.scalar(
            select(func.count(Booking.id)).where(Booking.vehicle_id == vehicle_id)
        )
        assert count == 1


def test_preferences_prioritize_slots_and_limit_automatic_offers(isolated_postgres):
    from app.modules.scheduling.models import WaitlistEntry
    from app.modules.scheduling.schemas import WaitlistCreate

    with Session(isolated_postgres) as db:
        manager, students, instructors, vehicle, route = _seed_scheduling_data(db, extra_resources=3)
        start = (datetime.now(UTC) + timedelta(days=3)).replace(hour=3, minute=30, second=0, microsecond=0)
        weekday = start.weekday()
        db.get(Account, students[1]).preferred_windows = [
            {"weekdays": [weekday], "start": "13:00", "end": "16:00"},
        ]
        db.get(Account, students[2]).preferred_windows = [
            {"weekdays": [weekday], "start": "09:00", "end": "12:00"},
        ]
        db.flush()
        slots = service.list_availability(
            db, category="two_wheeler", kind="trial", range_start=start,
            range_end=start + timedelta(hours=10), student_id=students[1],
        )
        assert slots[0].preferred_time
        assert any(not slot.preferred_time for slot in slots)
        for student_id in students[1:]:
            service.create_waitlist_entry(db, db.get(Account, student_id), WaitlistCreate(
                category="two_wheeler", kind="trial", date_from=start.date(), date_to=start.date(),
                route_id=route.id, pickup="School", dropoff="Campus",
            ))
        booking = service.create_booking(db, manager, BookingCreate(
            student_id=students[0], category="two_wheeler", kind="trial",
            instructor_id=instructors[0], vehicle_id=vehicle.id, route_id=route.id,
            pickup="School", dropoff="Campus", start_at=start, end_at=start + timedelta(hours=1),
        ))
        service.cancel_booking(db, booking, manager)
        entries = {row.student_id: row.status for row in db.scalars(select(WaitlistEntry))}
        assert entries == {students[1]: "waiting", students[2]: "offered"}


def test_fifteen_concurrent_trials_share_eight_vehicles(isolated_postgres):
    from threading import Barrier

    with Session(isolated_postgres) as db:
        manager, students, instructors, _, route = _seed_scheduling_data(db, extra_resources=15)
        db.add_all([
            Vehicle(category="two_wheeler", active=True, plate=f"POOL-{i}") for i in range(7)
        ])
        actor = SimpleNamespace(id=manager.id, role="manager")
        route_id = route.id
        db.commit()

    start = (datetime.now(UTC) + timedelta(days=2)).replace(hour=6, minute=30, second=0, microsecond=0)
    end = start + timedelta(hours=1)
    ready = Barrier(15, timeout=15)
    allocated = Barrier(15, timeout=15)

    def reserve(index):
        with Session(isolated_postgres) as db:
            request = BookingCreate(
                student_id=students[index], instructor_id=instructors[index], route_id=route_id,
                category="two_wheeler", kind="trial", start_at=start, end_at=end,
                pickup="School", dropoff="Campus",
            )
            db.connection()
            ready.wait()
            try:
                service.create_booking(db, actor, request)
            except HTTPException as error:
                db.rollback()
                assert error.status_code == 409 and "No vehicle" in error.detail
                allocated.wait()
                return students[index]
            # Keep successful allocations uncommitted until every contender has tried.
            allocated.wait()
            db.commit()
            return None

    with ThreadPoolExecutor(max_workers=15) as pool:
        rejected = [sid for sid in pool.map(reserve, range(15)) if sid is not None]
    assert len(rejected) == 7
    with Session(isolated_postgres) as db:
        bookings = db.scalars(select(Booking)).all()
        assert len(bookings) == len({row.vehicle_id for row in bookings}) == 8
        assert all(row.status == "confirmed" for row in bookings)
        assert {row.student_id for row in bookings} == set(students) - set(rejected)
        for sid in rejected:
            alternatives = service.list_availability(
                db, student_id=sid, category="two_wheeler", kind="trial",
                range_start=start, range_end=end + timedelta(hours=2),
            )
            assert alternatives and all(slot.start_at >= end for slot in alternatives)
