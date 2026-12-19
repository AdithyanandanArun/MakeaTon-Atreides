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
from app.modules.identity.models import OperationsAccount as Account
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
scooter_lesson = timedelta(minutes=30)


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


def test_last_credit_and_rollback(sessions, monkeypatch):
    from app.modules.licensing import service as licensing
    from app.modules.licensing.schemas import Eligibility
    monkeypatch.setattr(licensing, "practical_eligibility", lambda *a, **kw: Eligibility(eligible=True))
    with sessions.begin() as db:
        student = convert(db, "Learner", "1234567890", "enrolment")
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
                duration_minutes=30,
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
                        end_at=start + i * hour + scooter_lesson,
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


def test_manager_to_student_handoff(sessions, monkeypatch):
    from fastapi.testclient import TestClient
    from app.db.session import get_db
    from app.modules.identity.models import Role
    from app.modules.identity.schemas import Signup
    from app.modules.identity.service import create_account

    credentials = dict(email="manager@example.com", password=uuid4().hex)
    with sessions() as db:
        create_account(db, Signup(display_name="Manager", **credentials), Role.ADMINISTRATOR)

    def database():
        with sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, database)
    with TestClient(app) as client:

        def call(method, path, body=None):
            response = client.request(method, "/api/v1" + path, json=body)
            assert response.is_success, response.text
            return response.json()

        def login(data):
            call("POST", "/auth/login", data)

        login(credentials)
        lead = call(
            "POST",
            "/enquiries",
            dict(name="Student", phone="9876543210", source="phone"),
        )
        profile = call(
            "POST", f"/enquiries/{lead['id']}/convert", dict(kind="enrolment")
        )
        student = profile["converted_student_id"]
        account = dict(email="learner@example.com", password=uuid4().hex)
        call(
            "POST",
            "/auth/accounts",
            dict(**account, role="student", student_id=student, display_name="Student"),
        )
        course = call(
            "POST",
            "/courses",
            dict(
                name="City",
                category="combined",
                price=2000,
                lesson_count=10,
                duration_days=20,
                curriculum="Road",
                requirements="",
            ),
        )
        invoice = call(
            "POST",
            "/billing/invoices",
            dict(course_id=course["id"], student_id=student, category=category),
        )
        payment = dict(amount=2000, method="cash", idempotency_key=uuid4().hex)
        path = f"/billing/invoices/{invoice['id']}/payments"
        assert call("POST", path, payment) == call("POST", path, payment)
        assert float(call("GET", "/dashboard")["stats"]["today_revenue"]) == 2000
        coach_login = dict(email="coach@example.com", password=uuid4().hex)
        coach = call(
            "POST", "/auth/accounts", dict(**coach_login, display_name="Coach", role="instructor")
        )
        call(
            "POST",
            "/instructors",
            dict(
                id=coach["operations_id"],
                qualifications="A",
                categories=[category],
                weekdays=list(range(7)),
                opens="07:00",
                closes="19:00",
            ),
        )
        call("PUT", f"/instructors/allocation/{student}?instructor_id={coach['operations_id']}")
        assert call("GET", "/instructors")[0]["students"] == 1
        route = call(
            "POST",
            "/routes",
            dict(
                name="Loop",
                categories=[category],
                pickups=["North"],
                dropoffs=["South"],
                distance_km=6,
                duration_minutes=30,
                difficulty="beginner",
            ),
        )
        car = call("POST", "/fleet/vehicles", dict(category=category, plate="TEST-01"))
        login(account)
        assert client.get("/api/v1/auth/accounts").status_code == 403
        assert client.get("/api/v1/dashboard").status_code == 403
        data = call("GET", "/billing/overview")
        assert len(data["payments"]) == 1 and data["balances"][0]["available"] == 10

        lesson = dict(
            kind="practical",
            category=category,
            instructor_id=coach["operations_id"],
            route_id=route["id"],
            vehicle_id=car["id"],
            pickup="North",
            dropoff="South",
            start_at=start.isoformat(),
            end_at=(start + scooter_lesson).isoformat(),
        )
        assert client.post("/api/v1/scheduling/bookings", json=lesson).status_code == 403
        from app.modules.licensing import service as licensing
        from app.modules.licensing.schemas import Eligibility
        monkeypatch.setattr(licensing, "practical_eligibility", lambda *a, **kw: Eligibility(eligible=True))
        assert (
            client.post(
                "/api/v1/scheduling/bookings", json=dict(lesson, pickup="Wrong")
            ).status_code
            == 422
        )
        booking = call("POST", "/scheduling/bookings", lesson)
        login(coach_login)
        assert call("GET", "/scheduling/bookings")[0]["student_name"] == "Student"
        from app.modules.scheduling import service as scheduling
        from app.modules.billing.models import TeachingRecord

        class LessonClock(datetime):
            current = start

            @classmethod
            def now(cls, tz=None):
                return cls.current.astimezone(tz)

        monkeypatch.setattr(scheduling, "datetime", LessonClock)
        for state in ["attended", "completed", "completed"]:
            if state == "completed":
                LessonClock.current = start + timedelta(minutes=47)
            call(
                "PATCH",
                f"/scheduling/bookings/{booking['id']}/status",
                dict(status=state),
            )
        with sessions() as db:
            assert db.scalars(select(TeachingRecord.actual_minutes)).one() == 47
        record = call("GET", f"/lessons/{booking['id']}/record")
        assert [e["event_type"] for e in record["history"]].count(
            "lesson.completed"
        ) == 1
        login(account)
        assert call("GET", "/billing/overview")["balances"][0]["used"] == 1


def test_peak_demand_waitlist_and_reallocation(sessions):
    """15 independent learners race for eight staff–vehicle pairs in one window."""
    from sqlalchemy import event
    from app.modules.scheduling import service
    from app.modules.scheduling.models import WaitlistEntry
    from app.modules.scheduling.schemas import WaitlistCreate

    with sessions.begin() as db:
        students = [convert(db, f"Learner {i}", f"98870000{i:02d}", "trial").id for i in range(15)]
        coaches = [Account(name=f"Coach {i}", role="instructor") for i in range(8)]
        vehicles = [Vehicle(plate=f"PK-{i}", category=category) for i in range(8)]
        route = Route(name="Market", categories=[category], pickups=["North"], dropoffs=["East"],
                      checkpoints=[], distance_km=8, duration_minutes=60, difficulty="beginner", active=True)
        db.add_all([*coaches, *vehicles, route])
        db.flush()
        for coach in coaches:
            db.add(Instructor(id=coach.id, qualifications="A", categories=[category],
                              weekdays=list(range(7)), opens="06:00", closes="20:00", leave=[], active=True))

    common = dict(kind="trial", category=category, route_id=route.id, pickup="North", dropoff="East")
    barrier = Barrier(len(students))

    def attempt(index):
        pair = index % len(coaches)
        sid = students[index]
        with sessions() as db:
            actor = db.get(Account, sid)
            barrier.wait(timeout=30)
            try:
                booking = create_booking(db, actor, BookingCreate(
                    **common, instructor_id=coaches[pair].id,
                    start_at=start, end_at=start + hour,
                ))
                db.commit()
                return booking.id
            except HTTPException as exc:
                assert exc.status_code == 409
                db.rollback()
                wait = WaitlistCreate(**common, date_from=start.date(), date_to=start.date())
                entry = service.create_waitlist_entry(db, actor, wait)
                assert service.create_waitlist_entry(db, actor, wait).id == entry.id
                db.commit()
                return None

    with ThreadPoolExecutor(len(students)) as pool:
        outcomes = list(pool.map(attempt, range(len(students))))
    assert outcomes.count(None) == 7
    with sessions.begin() as db:
        bookings = db.scalars(select(Booking)).all()
        assert len(bookings) == len({b.vehicle_id for b in bookings}) == len({b.instructor_id for b in bookings}) == 8
        waiting = db.scalars(select(WaitlistEntry).order_by(WaitlistEntry.created_at, WaitlistEntry.id)).all()
        assert len(waiting) == 7
        queries = []
        event.listen(db.connection(), "before_cursor_execute", lambda *args: queries.append(args[2]))
        report = service.capacity_report(db, category=category, kind="trial", range_start=start,
                                         range_end=start + timedelta(days=7))
        assert len(queries) <= 12, f"{len(queries)} SQL calls for a week of slots"
        first = report[0]
        assert first["compatible_capacity"] == first["confirmed_allocations"] == 8
        assert first["available_capacity"] == 0
        assert first["unresolved_demand"] == first["waiting_requests"] == 7
        queries.clear()
        alternatives = service.list_availability(db, category=category, kind="trial", range_start=start,
                                                 range_end=start + 3 * hour, student_id=waiting[0].student_id)
        assert alternatives[0].start_at == start + hour
        assert len(queries) <= 18, f"{len(queries)} SQL calls for alternative slots"
        from app.modules.scheduling.schemas import BookingReschedule
        original = bookings[0]
        actor = db.get(Account, original.student_id)
        alternative = service.list_availability(
            db, category=category, kind="trial", range_start=start, range_end=start + 2 * hour,
            student_id=actor.id, omit_booking_id=original.id,
        )
        assert any(slot.start_at == start + timedelta(minutes=30) for slot in alternative)
        with pytest.raises(HTTPException) as conflict:
            service.reschedule_booking(db, original, actor, BookingReschedule(
                instructor_id=bookings[1].instructor_id, start_at=start + timedelta(minutes=30),
                end_at=start + timedelta(minutes=90),
            ))
        assert conflict.value.status_code == 409
        db.refresh(original)
        assert original.status == "confirmed" and original.start_at == start
        # Ineligible first entry is skipped. The next eligible invitation is single use.
        db.get(Account, waiting[0].student_id).active = False
        db.flush()
        original = bookings[0]
        service.cancel_booking(db, original, db.get(Account, original.student_id))
        assert [w.status for w in waiting] == ["waiting", "offered"] + ["waiting"] * 5
        offered = waiting[1]
        learner = db.get(Account, offered.student_id)
        replacement = service.accept_waitlist_offer(db, offered, learner, original.vehicle_id)
        assert replacement.start_at == start
        with pytest.raises(HTTPException) as err:
            service.accept_waitlist_offer(db, offered, learner, original.vehicle_id)
        assert err.value.status_code == 409
        assert db.scalar(select(func.count()).select_from(Booking).where(Booking.status == "confirmed")) == 8


@pytest.mark.parametrize(("minutes", "school", "consumed"), [
    (179, False, 1), (180, False, 0), (181, False, 0), (10, True, 0),
])
def test_exact_cancellation_policy(sessions, monkeypatch, minutes, school, consumed):
    from app.modules.billing.models import CreditLedger
    from app.modules.scheduling import service

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return (start - timedelta(minutes=minutes)).astimezone(tz)

    monkeypatch.setattr(service, "datetime", Clock)
    with sessions.begin() as db:
        student = convert(db, "Learner", "9444234567", "enrolment")
        manager = Account(name="Manager", role="manager")
        vehicle = Vehicle(plate="CANCEL-TEST", category=category)
        account = CreditAccount(student_id=student.id, category=category)
        db.add_all([manager, vehicle, account])
        db.flush()
        lot = CreditLot(account_id=account.id, student_id=student.id, category=category,
                        original_credits=1, available_credits=1)
        booking = Booking(student_id=student.id, vehicle_id=vehicle.id, category=category,
                          kind="practical", start_at=start, end_at=start + scooter_lesson)
        db.add_all([lot, booking])
        db.flush()
        reserve_credit(db, booking)
        actor = manager if school else db.get(Account, student.id)
        service.cancel_booking(db, booking, actor)
        service.cancel_booking(db, booking, actor)
        assert (lot.used_credits, lot.reserved_credits, lot.available_credits) == (consumed, 0, 1 - consumed)
        assert list(db.scalars(select(CreditLedger.event_type).order_by(CreditLedger.id))) == [
            "reserve", "late_cancel" if consumed else "cancel_release",
        ]
