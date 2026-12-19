"""Shared lesson seats on PostgreSQL: constraints, last-seat races, per-seat credits."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from zoneinfo import ZoneInfo
import os
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.modules.billing.models import CreditAccount, CreditLot
from app.modules.fleet.models import Vehicle
from app.modules.identity.models import OperationsAccount as Account
from app.modules.instructors.models import Instructor
from app.modules.routes.models import Route
from app.modules.scheduling import service, special  # noqa: F401 - registers its tables
from app.modules.scheduling.models import Booking
from app.modules.scheduling.schemas import BookingCreate, BookingStatusUpdate, SessionJoin
from app.modules.students.service import convert

IST = ZoneInfo("Asia/Kolkata")
URL = os.getenv("SCHEDULING_TEST_DATABASE_URL")


def _engine(schema):
    if not URL:
        pytest.skip("Set SCHEDULING_TEST_DATABASE_URL to a PostgreSQL database ending in _test.")
    parsed = make_url(URL)
    assert parsed.get_backend_name() == "postgresql"
    assert parsed.host in ("localhost", "127.0.0.1", "::1"), "Tests require a local database"
    assert not ({"host", "hostaddr", "service", "options"} & parsed.query.keys())
    assert not os.getenv("PGHOSTADDR") and not os.getenv("PGSERVICE")
    assert parsed.database and parsed.database.endswith("_test")
    return create_engine(URL, connect_args={"options": f"-csearch_path={schema},public"})


@pytest.fixture
def sessions(monkeypatch):
    from app.modules.licensing import service as licensing
    from app.modules.licensing.schemas import Eligibility

    monkeypatch.setattr(licensing, "practical_eligibility", lambda *a, **kw: Eligibility(eligible=True))
    schema = "grp_" + uuid4().hex
    _engine("public")  # skip/validate
    admin = create_engine(URL)
    with admin.begin() as conn:
        assert conn.scalar(text("SELECT EXISTS (SELECT 1 FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'btree_gist' AND n.nspname = 'public')")), "Install btree_gist in public in the disposable local test database first"
        conn.exec_driver_sql("CREATE SCHEMA " + schema)
    engine = _engine(schema)
    try:
        Base.metadata.create_all(engine, checkfirst=False)
        yield sessionmaker(engine, expire_on_commit=False, autoflush=False)
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.exec_driver_sql("DROP SCHEMA " + schema + " CASCADE")
        admin.dispose()


def day(hour=6, minute=0, days=3):
    base = datetime.now(IST).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return (base + timedelta(days=days)).astimezone(UTC)


def seed(sessions, category="four_wheeler", learners=4, credits=3):
    with sessions.begin() as db:
        coach = Account(name="Coach", role="instructor")
        db.add(coach)
        db.flush()
        db.add(Instructor(id=coach.id, qualifications="A", categories=[category], weekdays=list(range(7)),
                          opens="06:00", closes="20:00", leave=[], active=True))
        db.add_all([Vehicle(plate=uuid4().hex[:8], category=category), Vehicle(plate=uuid4().hex[:8], category=category)])
        db.add(Route(name="City", categories=[category], pickups=["A"], dropoffs=["B"], checkpoints=[],
                     distance_km=5, duration_minutes=30, difficulty="beginner", active=True))
        ids = []
        for n in range(learners):
            student = convert(db, f"Learner {n}", f"98000000{n:02d}", "enrolment")
            account = CreditAccount(student_id=student.id, category=category)
            db.add(account)
            db.flush()
            db.add(CreditLot(account_id=account.id, student_id=student.id, category=category,
                             original_credits=credits, available_credits=credits))
            ids.append(student.id)
        db.flush()
        return coach.id, ids


def create(db, student_id, coach_id, start, minutes=45, category="four_wheeler", **extra):
    return service.create_booking(db, db.get(Account, student_id), BookingCreate(
        kind="practical", category=category, instructor_id=coach_id, route_id=db.scalar(select(Route.id).order_by(Route.id.desc())), pickup="A", dropoff="B",
        start_at=start, end_at=start + timedelta(minutes=minutes), **extra))


def join(db, student_id, session_id):
    return service.join_session(db, db.get(Account, student_id), session_id, SessionJoin(pickup="A", dropoff="B"))


def test_car_seats_fill_to_three_and_fourth_is_refused(sessions):
    coach, students = seed(sessions)
    start = day()
    with sessions.begin() as db:
        first = create(db, students[0], coach, start)
        assert first.session_id == first.id
    with sessions.begin() as db:
        assert join(db, students[1], first.id).session_id == first.id
        assert join(db, students[2], first.id).vehicle_id == first.vehicle_id
    with pytest.raises(HTTPException) as refused, sessions.begin() as db:
        join(db, students[3], first.id)
    assert refused.value.status_code == 409 and "seat" in refused.value.detail
    with sessions() as db:
        listed = service.open_sessions(db, range_start=start - timedelta(days=1), range_end=start + timedelta(days=1))
        assert listed == []  # full


def test_scooter_and_refresher_are_never_shared(sessions):
    coach, students = seed(sessions, "two_wheeler")
    with sessions.begin() as db:
        scooter = create(db, students[0], coach, day(), 30, "two_wheeler")
    with pytest.raises(HTTPException) as refused, sessions.begin() as db:
        join(db, students[1], scooter.id)
    assert refused.value.status_code == 409
    coach, students = seed(sessions)
    with sessions.begin() as db:
        refresher = create(db, students[0], coach, day(8), 60, refresher=True)
    with pytest.raises(HTTPException), sessions.begin() as db:
        join(db, students[1], refresher.id)


def test_durations_and_school_hours(sessions):
    coach, students = seed(sessions, "two_wheeler")
    for minutes in (45, 60, 15):
        with pytest.raises(HTTPException) as bad, sessions.begin() as db:
            create(db, students[0], coach, day(), minutes, "two_wheeler")
        assert bad.value.status_code == 422
    with pytest.raises(HTTPException) as early, sessions.begin() as db:
        create(db, students[0], coach, day(5, 30), 30, "two_wheeler")
    assert early.value.status_code == 409
    with sessions.begin() as db:
        create(db, students[0], coach, day(19, 30), 30, "two_wheeler")  # ends exactly 20:00
    with pytest.raises(HTTPException) as over, sessions.begin() as db:
        create(db, students[1], coach, day(19, 45), 30, "two_wheeler")
    assert over.value.status_code == 409


def test_last_seat_race_admits_exactly_the_free_seats(sessions):
    coach, students = seed(sessions, learners=5)
    with sessions.begin() as db:
        first = create(db, students[0], coach, day())
    barrier = Barrier(4)

    def attempt(student):
        barrier.wait(timeout=10)
        try:
            with sessions.begin() as db:
                join(db, student, first.id)
            return True
        except HTTPException as exc:
            assert exc.status_code == 409
            return False

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(attempt, students[1:]))
    assert sorted(results) == [False, False, True, True]
    with sessions() as db:
        assert len(db.scalars(select(Booking).where(Booking.session_id == first.id)).all()) == 3


def test_database_exclusions_allow_one_session_but_not_two(sessions):
    coach, students = seed(sessions)
    start = day()
    with sessions.begin() as db:
        first = create(db, students[0], coach, start)
        join(db, students[1], first.id)
        vehicle = first.vehicle_id
    other = 2 if vehicle == 1 else 1
    row = dict(category="four_wheeler", kind="practical",
               start_at=start + timedelta(minutes=15), end_at=start + timedelta(minutes=60))
    # A different session cannot overlap the coach or the car, nor can a learner be in two seats.
    for extra in ({"vehicle_id": other, "instructor_id": coach, "student_id": students[2]},
                  {"vehicle_id": vehicle, "student_id": students[2]},
                  {"vehicle_id": other, "student_id": students[1]}):
        with pytest.raises(IntegrityError) as clash, sessions.begin() as db:
            db.add(Booking(**row, **extra))
        assert clash.value.orig.sqlstate == "23P01"
    # Fleet-style rows with no session id still block as their own session.
    with pytest.raises(IntegrityError) as blocked, sessions.begin() as db:
        db.add(Booking(vehicle_id=vehicle, category="four_wheeler", kind="maintenance",
                       start_at=start, end_at=start + timedelta(minutes=45)))
    assert blocked.value.orig.sqlstate == "23P01"


def test_credit_cancellation_and_attendance_are_per_seat(sessions):
    coach, students = seed(sessions, credits=2)
    with sessions.begin() as db:
        first = create(db, students[0], coach, day())
        second = join(db, students[1], first.id)
        third = join(db, students[2], first.id)
    # Move the whole session to two hours from now to exercise the late boundary.
    soon = datetime.now(UTC) + timedelta(hours=2)
    with sessions.begin() as db:
        db.execute(text("UPDATE bookings SET start_at=:a, end_at=:b WHERE session_id=:s"),
                   {"a": soon, "b": soon + timedelta(minutes=45), "s": first.id})
    with sessions.begin() as db:
        service.cancel_booking(db, db.get(Booking, second.id), db.get(Account, students[1]))  # late: consumes credit
    with sessions.begin() as db:
        service.cancel_booking(db, db.get(Booking, third.id), db.get(Account, coach))  # school side keeps credit
    with sessions() as db:
        def lot(student):
            row = db.scalars(select(CreditLot).where(CreditLot.student_id == student)).one()
            return row.available_credits, row.reserved_credits, row.used_credits
        assert lot(students[1]) == (1, 0, 1)
        assert lot(students[2]) == (2, 0, 0)
        assert lot(students[0]) == (1, 1, 0)
        assert [db.get(Booking, i).status for i in (first.id, second.id, third.id)] == ["confirmed", "cancelled", "cancelled"]

    # Attendance and completion change only the seat they name.
    past = datetime.now(UTC) - timedelta(hours=2)
    with sessions.begin() as db:
        db.execute(text("UPDATE bookings SET start_at=:a, end_at=:b WHERE id=:i"),
                   {"a": past, "b": past + timedelta(minutes=45), "i": first.id})
    with sessions.begin() as db:
        staff = db.get(Account, coach)
        seat = db.get(Booking, first.id)
        service.update_status(db, seat, staff, BookingStatusUpdate(status="attended"))
        seat.actual_teaching_started_at = past
        service.update_status(db, seat, staff, BookingStatusUpdate(status="completed"))
    with sessions() as db:
        assert db.get(Booking, first.id).status == "completed"
        row = db.scalars(select(CreditLot).where(CreditLot.student_id == students[0])).one()
        assert (row.available_credits, row.reserved_credits, row.used_credits) == (1, 0, 1)


def test_cancelling_one_seat_keeps_coach_and_car_until_the_last_seat_leaves(sessions):
    coach, students = seed(sessions, credits=1)
    start = day()
    with sessions.begin() as db:
        first = create(db, students[0], coach, start)
        second = join(db, students[1], first.id)
    with sessions.begin() as db:
        service.cancel_booking(db, db.get(Booking, first.id), db.get(Account, students[0]))
    with pytest.raises(HTTPException), sessions.begin() as db:
        create(db, students[2], coach, start + timedelta(minutes=30))
    with sessions.begin() as db:
        service.cancel_booking(db, db.get(Booking, second.id), db.get(Account, students[1]))
    with sessions.begin() as db:
        assert create(db, students[2], coach, start + timedelta(minutes=30)).session_id


def test_migration_backfills_one_participant_sessions_with_same_ids():
    schema = "mig_" + uuid4().hex
    _engine("public")
    admin = create_engine(URL)
    with admin.begin() as conn:
        assert conn.scalar(text("SELECT EXISTS (SELECT 1 FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace WHERE e.extname = 'btree_gist' AND n.nspname = 'public')")), "Install btree_gist in public in the disposable local test database first"
        conn.exec_driver_sql("CREATE SCHEMA " + schema)
        # Prevent Alembic from discovering a public version table via search_path.
        conn.exec_driver_sql(f"CREATE TABLE {schema}.alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)")
    from alembic import command
    from alembic.config import Config

    here = os.path.dirname(__file__)
    cfg = Config(os.path.join(here, "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(here, "..", "migrations"))
    from app.core.config import get_settings

    old = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = URL + ("&" if "?" in URL else "?") + f"options=-csearch_path%3D{schema},public"
    get_settings.cache_clear()
    engine = _engine(schema)
    try:
        command.upgrade(cfg, "v2_assurance")
        with engine.begin() as conn:
            assert conn.scalar(text("SELECT current_schema()")) == schema
            for table in ("alembic_version", "vehicles", "bookings"):
                assert conn.scalar(text("SELECT to_regclass(:name)"), {"name": f"{schema}.{table}"}) is not None
            vehicle = conn.execute(text("INSERT INTO vehicles (plate, category) VALUES ('MIG1','four_wheeler') RETURNING id")).scalar()
            for hours in (48, 52):
                conn.execute(text(
                    "INSERT INTO bookings (vehicle_id, category, start_at, end_at, status, kind, journey_state) "
                    "VALUES (:v,'four_wheeler', now()+make_interval(hours => :h), now()+make_interval(hours => :h, mins => 45),"
                    "'confirmed','maintenance','scheduled')"), {"v": vehicle, "h": hours})
            before = conn.execute(text("SELECT id FROM bookings ORDER BY id")).scalars().all()
        command.upgrade(cfg, "v3_groups")
        with engine.begin() as conn:
            assert conn.execute(text("SELECT id, session_id FROM bookings ORDER BY id")).all() == [(i, i) for i in before]
        command.downgrade(cfg, "v2_assurance")
        with engine.begin() as conn:
            assert "session_id" not in conn.execute(text(
                "SELECT string_agg(column_name, ',') FROM information_schema.columns "
                "WHERE table_schema=:s AND table_name='bookings'"), {"s": schema}).scalar()
    finally:
        engine.dispose()
        get_settings.cache_clear()
        if old is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old
        with admin.begin() as conn:
            conn.exec_driver_sql("DROP SCHEMA " + schema + " CASCADE")
        admin.dispose()


def test_batch_keeps_off_grid_turns_and_reserves_full_window(sessions):
    from app.modules.scheduling.schemas import BookingReallocationBatch
    from app.modules.scheduling.physical import PhysicalReservation

    coach, learners = seed(sessions)
    start = day()
    with sessions.begin() as db:
        manager = Account(name="Office", role="manager")
        db.add(manager)
        first = create(db, learners[0], coach, start)
        rows = [first, join(db, learners[1], first.id), join(db, learners[2], first.id)]
        vehicle = db.scalar(select(Vehicle.id).where(Vehicle.id != first.vehicle_id))
        batch = BookingReallocationBatch(bookings=[
            dict(booking_id=row.id, vehicle_id=vehicle,
                 start_at=row.start_at + timedelta(hours=3), end_at=row.end_at + timedelta(hours=3))
            for row in rows
        ])
        service.reallocate_bookings(db, manager, batch)
        db.expire_all()
        physical = db.get(PhysicalReservation, first.id)
        assert physical.vehicle_id == vehicle
        assert physical.start_at == start + timedelta(hours=3)
        assert physical.end_at == physical.start_at + timedelta(minutes=135)
        assert [row.start_at for row in rows] == [
            physical.start_at + timedelta(minutes=offset) for offset in (0, 45, 90)
        ]
