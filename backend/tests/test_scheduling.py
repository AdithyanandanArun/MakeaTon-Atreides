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
from app.modules.fleet.models import Vehicle  # register external foreign-key targets
from app.modules.identity.models import Account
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


@pytest.fixture(scope="module")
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
        db.add(Student(id=student_account.id, phone=f"555{student_account.id:07d}", practical_eligible=True))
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
        duration_minutes=60,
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
                    end_at=start + timedelta(hours=1), status="confirmed", kind="practical",
                ),
                Booking(
                    student_id=students[0], instructor_id=instructors[0], vehicle_id=vehicle.id,
                    route_id=route.id, category="two_wheeler", start_at=start + timedelta(hours=1),
                    end_at=start + timedelta(hours=2), status="confirmed", kind="practical",
                ),
            ]
        )
        db.commit()
        first_start = start + timedelta(hours=2)
        db.add(
            Booking(
                student_id=students[0], instructor_id=instructors[0], vehicle_id=vehicle.id,
                route_id=route.id, category="two_wheeler", start_at=first_start,
                end_at=first_start + timedelta(hours=1), status="confirmed", kind="practical",
            )
        )
        db.flush()
        db.rollback()
        count = db.scalar(select(func.count(Booking.id)))
        assert count == 2


