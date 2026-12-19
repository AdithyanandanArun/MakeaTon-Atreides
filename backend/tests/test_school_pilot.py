"""Opt-in school-scale allocation exercise against a disposable PostgreSQL schema.

Run with TEST_SCHOOL_PILOT=1 and TEST_DATABASE_URL pointing to a disposable
PostgreSQL database with btree_gist installed. The shared sessions fixture
creates and removes its own schema; this is not a throughput benchmark.
"""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import os
from threading import Barrier

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.modules.fleet.models import Vehicle
from app.modules.identity.models import OperationsAccount as Account
from app.modules.instructors.models import Instructor
from app.modules.routes.models import Route
from app.modules.scheduling.models import Booking
from app.modules.scheduling.schemas import BookingCreate
from app.modules.scheduling.service import create_booking
from app.modules.students.service import convert
from test_operations_postgres import sessions  # noqa: F401 - shared disposable schema fixture


@pytest.mark.skipif(
    os.getenv("TEST_SCHOOL_PILOT") != "1",
    reason="Set TEST_SCHOOL_PILOT=1 to opt in to the disposable PostgreSQL pilot",
)
def test_school_scale_concurrent_allocations(sessions):
    """Six windows each contain two learners competing for ten resource pairs."""
    start = (datetime.now(UTC) + timedelta(days=3)).replace(
        hour=6, minute=0, second=0, microsecond=0
    )
    hour = timedelta(hours=1)
    with sessions.begin() as db:
        learners = [
            convert(db, f"Pilot learner {i}", f"98765{i:05d}", "trial").id
            for i in range(120)
        ]
        coaches = [Account(name=f"Pilot instructor {i}", role="instructor") for i in range(10)]
        cars = [Vehicle(plate=f"PILOT-CAR-{i:02d}", category="four_wheeler") for i in range(12)]
        scooters = [Vehicle(plate=f"PILOT-SCOOTER-{i:02d}", category="two_wheeler") for i in range(6)]
        routes = [
            Route(name=f"Pilot {category}", categories=[category], pickups=["School"],
                  dropoffs=["Market"], checkpoints=[], distance_km=5,
                  duration_minutes=60, difficulty="beginner", active=True)
            for category in ("four_wheeler", "two_wheeler")
        ]
        db.add_all([*coaches, *cars, *scooters, *routes])
        db.flush()
        for coach in coaches:
            db.add(Instructor(id=coach.id, qualifications="A", categories=["four_wheeler", "two_wheeler"],
                              weekdays=list(range(7)), opens="06:00", closes="20:00", leave=[], active=True))
        coach_ids = [coach.id for coach in coaches]
        pairs = [("four_wheeler", car.id, routes[0].id) for car in cars[:6]] + [
            ("two_wheeler", scooter.id, routes[1].id) for scooter in scooters[:4]
        ]
        vehicle_ids = {vehicle.id for vehicle in [*cars, *scooters]}

    outcomes = []
    for window in range(6):
        barrier = Barrier(20)

        def attempt(index):
            pair = index % 10
            category, vehicle_id, route_id = pairs[pair]
            learner_id = learners[window * 20 + index]
            barrier.wait(timeout=30)
            with sessions() as db:
                try:
                    booking = create_booking(db, db.get(Account, learner_id), BookingCreate(
                        kind="trial", category=category, instructor_id=coach_ids[pair],
                        vehicle_id=vehicle_id, route_id=route_id, pickup="School", dropoff="Market",
                        start_at=start + window * hour, end_at=start + (window + 1) * hour,
                    ))
                    db.commit()
                    return ("confirmed", booking.id, learner_id, window, pair)
                except HTTPException as exc:
                    db.rollback()
                    assert exc.status_code == 409, (exc.status_code, exc.detail)
                    assert "instructor" in exc.detail.lower() or "resource" in exc.detail.lower(), exc.detail
                    return ("conflict", None, learner_id, window, pair)

        with ThreadPoolExecutor(max_workers=20) as pool:
            wave = list(pool.map(attempt, range(20)))
        assert Counter(result[0] for result in wave) == {"confirmed": 10, "conflict": 10}
        assert all(Counter(result[0] for result in wave if result[4] == pair)
                   == {"confirmed": 1, "conflict": 1} for pair in range(10))
        outcomes.extend(wave)

    assert Counter(result[0] for result in outcomes) == {"confirmed": 60, "conflict": 60}
    assert len({result[2] for result in outcomes}) == 120
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Instructor)) == 10
        assert db.scalar(select(func.count()).select_from(Vehicle).where(Vehicle.category == "four_wheeler")) == 12
        assert db.scalar(select(func.count()).select_from(Vehicle).where(Vehicle.category == "two_wheeler")) == 6
        bookings = db.scalars(select(Booking)).all()
        assert len(bookings) == 60
        assert {b.id for b in bookings} == {result[1] for result in outcomes if result[0] == "confirmed"}
        assert len({b.student_id for b in bookings}) == 60
        assert all(b.status == "confirmed" and b.kind == "trial" and b.vehicle_id in vehicle_ids for b in bookings)
        assert Counter(b.category for b in bookings) == {"four_wheeler": 36, "two_wheeler": 24}
        for window in range(6):
            selected = [b for b in bookings if b.start_at == start + window * hour]
            assert len(selected) == len({b.instructor_id for b in selected}) == len({b.vehicle_id for b in selected}) == 10
    print("Pilot: 120 attempts, 60 confirmed, 60 conflicts; 36 car and 24 scooter bookings.")
