"""Exercise PostgreSQL locks and exclusion constraints in a disposable schema."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import os
from threading import Barrier
from uuid import uuid4
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from app.main import app
from app.db.base import Base
from app.modules.billing.models import CreditAccount, CreditLot
from app.modules.billing.service import reserve_credit, settle_credit
from app.modules.fleet.models import Vehicle
from app.modules.identity.models import Account
from app.modules.students.service import convert
from app.modules.instructors.models import Instructor
from app.modules.routes.models import Route
from app.modules.scheduling.models import Booking
from app.modules.scheduling.schemas import BookingCreate
from app.modules.scheduling.service import create_booking


@pytest.fixture
def sessions():
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        pytest.skip(
            "Set TEST_DATABASE_URL to a PostgreSQL test database with btree_gist"
        )
    engine = create_engine(url)
    schema = "ops_" + uuid4().hex
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE SCHEMA " + schema)
    isolated = create_engine(
        url, connect_args={"options": "-csearch_path=" + schema + ",public"}
    )
    try:
        Base.metadata.create_all(isolated, checkfirst=False)
        yield sessionmaker(isolated, expire_on_commit=False, autoflush=False)
    finally:
        isolated.dispose()
        with engine.begin() as conn:
            conn.exec_driver_sql("DROP SCHEMA " + schema + " CASCADE")
        engine.dispose()


category = "two_wheeler"
start = (datetime.now(UTC) + timedelta(days=3)).replace(
    hour=6, minute=0, second=0, microsecond=0
)
hour = timedelta(hours=1)


def race(fn):
    barrier = Barrier(2)

    def run(i):
        barrier.wait(timeout=10)
        return fn(i)

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(run, [0, 1])) == [False, True]


def test_vehicle_overlap_and_adjacent_slots(sessions):
    with sessions.begin() as db:
        db.add(Vehicle(plate="TEST", category=category))

    def reserve(offset):
        try:
            with sessions.begin() as db:
                db.add(
                    Booking(
                        vehicle_id=1,
                        category=category,
                        start_at=start + offset,
                        end_at=start + offset + hour,
                        kind="maintenance",
                    )
                )
            return True
        except IntegrityError as exc:
            assert exc.orig.sqlstate == "23P01"
            return False

    race(lambda i: reserve(timedelta()))
    assert reserve(hour)


def test_last_credit_and_rollback(sessions):
    with sessions.begin() as db:
        student = convert(db, "Learner", "1234567890", "enrolment")
        student.practical_eligible = True
        teacher = Account(name="Coach", role="instructor")
        db.add(teacher)
        db.flush()
        db.add(
            Instructor(
                id=teacher.id,
                qualifications="A",
                categories=[category],
                weekdays=list(range(7)),
                opens="07:00",
                closes="19:00",
                leave=[],
                active=True,
            )
        )
        db.add(Vehicle(plate="TEST", category=category))
        db.add(
            Route(
                name="City",
                categories=[category],
                pickups=["A"],
                dropoffs=["B"],
                checkpoints=[],
                distance_km=5,
                duration_minutes=60,
                difficulty="beginner",
                active=True,
            )
        )
        account = CreditAccount(student_id=student.id, category=category)
        db.add(account)
        db.flush()
        db.add(
            CreditLot(
                account_id=account.id,
                student_id=student.id,
                category=category,
                original_credits=1,
                available_credits=1,
            )
        )

    def book(i):
        try:
            with sessions.begin() as db:
                create_booking(
                    db,
                    db.get(Account, student.id),
                    BookingCreate(
                        kind="practical",
                        category=category,
                        instructor_id=teacher.id,
                        route_id=1,
                        vehicle_id=1,
                        pickup="A",
                        dropoff="B",
                        start_at=start + i * hour,
                        end_at=start + (i + 1) * hour,
                    ),
                )
            return True
        except HTTPException as exc:
            assert exc.status_code == 409 and "credit" in exc.detail
            return False

    race(book)
    with sessions.begin() as db:
        booking = db.scalars(select(Booking)).one()
        booking.status = "completed"
        settle_credit(db, booking)
        settle_credit(db, booking)
        lot = db.get(CreditLot, 1)
        assert (lot.used_credits, lot.reserved_credits, lot.available_credits) == (
            1,
            0,
            0,
        )


