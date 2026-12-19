"""SQLite contract tests for per-learner turns and the physical resource window."""
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, true
from sqlalchemy.orm import Session

from app.modules.courses.models import CourseEnrolment  # registers foreign key types
from app.modules.fleet.models import Vehicle
from app.modules.instructors import service as instructors
from app.modules.scheduling import service
from app.modules.scheduling.calendar import Reservations
from app.modules.scheduling.models import Booking
from app.modules.scheduling.physical import PhysicalReservation
from app.modules.scheduling.schemas import BookingCreate, SessionJoin
from app.modules.scheduling.special import SpecialSession


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://")
    for model in (Vehicle, Booking, PhysicalReservation, SpecialSession, service.AutoBooking):
        model.__table__.create(engine)
    policy = SimpleNamespace(car_minutes=45, scooter_minutes=30, refresher_minutes=60,
                             car_capacity=3, scooter_capacity=1, turnaround_minutes=5, cancellation_minutes=180)
    monkeypatch.setattr(service, "_physical_policy", lambda db: policy)
    monkeypatch.setattr(service, "_matching_preferences", lambda *args: (SimpleNamespace(active=False, mismatches=lambda *args: []), True))
    monkeypatch.setattr(service, "_validate_window", lambda *a, **k: None)
    monkeypatch.setattr(service, "_check_physical_window", lambda *a, **k: None)
    monkeypatch.setattr(service, "_validate_student", lambda *a, **k: None)
    monkeypatch.setattr(service, "_validate_resources", lambda *a, **k: (1, 2))
    monkeypatch.setattr(service, "_route_service", lambda: lambda *a, **k: None)
    monkeypatch.setattr(service, "_credit_service", lambda: (lambda *a, **k: None, lambda *a, **k: None))
    monkeypatch.setattr(service, "notify_student", lambda *a, **k: None)
    monkeypatch.setattr(service, "_event", lambda *a, **k: None)
    monkeypatch.setattr(service, "eligible_vehicle", lambda *a: true())
    monkeypatch.setattr(instructors, "eligible", lambda *a: True)
    with Session(engine) as session:
        session.add(Vehicle(id=1, plate="TEST", category="four_wheeler"))
        session.flush()
        yield session


def test_three_turns_last_seat_and_cancellation(db):
    start = datetime.now(UTC) + timedelta(days=3)
    actor = SimpleNamespace(id=1, role="student")
    first = service.create_booking(db, actor, BookingCreate(
        category="four_wheeler", kind="practical", instructor_id=2, vehicle_id=1,
        route_id=1, start_at=start, end_at=start + timedelta(minutes=45)))
    session_id = first.session_id
    second = service.join_session(db, SimpleNamespace(id=2, role="student"), session_id, SessionJoin(pickup="A", dropoff="B"))
    third = service.join_session(db, SimpleNamespace(id=3, role="student"), session_id, SessionJoin(pickup="A", dropoff="B"))
    assert [service._aware(b.start_at) for b in (first, second, third)] == [start, start + timedelta(minutes=50), start + timedelta(minutes=100)]
    assert len({b.id for b in (first, second, third)}) == 3
    assert service._aware(db.get(PhysicalReservation, session_id).end_at) == start + timedelta(minutes=145)
    with pytest.raises(HTTPException) as exc:
        service.join_session(db, SimpleNamespace(id=4, role="student"), session_id, SessionJoin(pickup="A", dropoff="B"))
    assert exc.value.status_code == 409
    service.cancel_booking(db, first, actor)
    assert db.get(PhysicalReservation, session_id).active
    replacement = service.join_session(db, SimpleNamespace(id=4, role="student"), session_id, SessionJoin(pickup="A", dropoff="B"))
    assert service._aware(replacement.start_at) == start
    assert second.status == third.status == "confirmed"


def test_calendar_blocks_later_turns(db):
    start = datetime.now(UTC) + timedelta(days=3)
    db.add(PhysicalReservation(session_id=10, instructor_id=2, vehicle_id=1, start_at=start,
                               end_at=start + timedelta(minutes=145), capacity=3,
                               turn_minutes=45, turnaround_minutes=5, active=True))
    db.flush()
    later = start + timedelta(minutes=100)
    rows = Reservations(db, start, start + timedelta(hours=4)).overlaps(later, later + timedelta(minutes=20))
    assert any(row.vehicle_id == 1 and row.instructor_id == 2 for row in rows)
    assert service._physical_conflict(db, later, later + timedelta(minutes=20), vehicle_id=1)


def test_migration_backfills_without_changing_booking_history():
    import importlib.util
    from pathlib import Path
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text

    path = Path(__file__).parents[1] / "migrations/versions/v3_physical.py"
    spec = importlib.util.spec_from_file_location("physical_migration_test", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE bookings (id INTEGER PRIMARY KEY, session_id INTEGER, instructor_id INTEGER, vehicle_id INTEGER, start_at DATETIME, end_at DATETIME, status VARCHAR)"))
        conn.execute(text("INSERT INTO bookings VALUES (1, 1, 2, 3, '2026-01-01 10:00:00', '2026-01-01 10:45:00', 'confirmed'), (2, 1, 2, 3, '2026-01-01 10:00:00', '2026-01-01 10:45:00', 'confirmed')"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
        row = conn.execute(text("SELECT capacity, turn_minutes, active FROM physical_reservations WHERE session_id=1")).one()
        assert tuple(row) == (2, 45, 1)
        assert conn.scalar(text("SELECT count(*) FROM bookings WHERE start_at='2026-01-01 10:00:00' AND end_at='2026-01-01 10:45:00'")) == 2
