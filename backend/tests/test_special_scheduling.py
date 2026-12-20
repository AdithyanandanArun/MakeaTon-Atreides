"""Dedicated simulator/theory sessions share student conflict rules."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
import os
from threading import Barrier
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.schema import CreateTable
from sqlalchemy.pool import StaticPool

from app.api.dependencies import operations_user
from app.db.base import Base
from app.db.session import get_db
from app.modules.billing.models import CheckoutOrder
from app.modules.billing.models import Invoice, InvoiceAdjustment, Payment
from app.modules.courses.models import Course, CourseEnrolment, CourseVersion
from app.modules.fleet.models import Vehicle
from app.modules.identity.models import OperationsAccount
from app.modules.instructors.models import Instructor
from app.modules.routes.models import Route
from app.modules.scheduling import service
from app.modules.scheduling.api import router as scheduling_router
from app.modules.scheduling.models import Booking, RecurringSchedule, SchedulingSettings
from app.modules.scheduling.special import (
    SpecialSession,
    SpecialSessionCapacity,
    SpecialSessionCreate,
    create_special_session,
)
from app.modules.students.models import Student


@pytest.fixture
def special_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = _special_tables()
    Base.metadata.create_all(engine, tables=tables)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with TestingSession() as db:
        manager = OperationsAccount(name="Manager", role="manager", active=True)
        first = OperationsAccount(name="Learner 1", role="student", active=True)
        second = OperationsAccount(name="Learner 2", role="student", active=True)
        db.add_all([manager, first, second])
        db.flush()
        db.add_all(
            [
                Student(id=first.id, phone=f"555{first.id:07d}"),
                Student(id=second.id, phone=f"555{second.id:07d}"),
                SpecialSessionCapacity(id=1, simulator_limit=1, theory_limit=1),
            ]
        )
        db.commit()
        manager_id, first_id, second_id = manager.id, first.id, second.id

    acting_user = {"user": None}

    def override_get_db():
        with TestingSession() as db:
            yield db

    def override_user():
        return acting_user["user"]

    app = FastAPI()
    app.include_router(scheduling_router, prefix="/api/v1")
    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[operations_user] = override_user
    try:
        with TestClient(app) as client:
            yield client, TestingSession, acting_user, manager_id, first_id, second_id
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(operations_user, None)
        Base.metadata.drop_all(engine, tables=list(reversed(tables)))
        engine.dispose()


def _special_tables():
    return [
        OperationsAccount.__table__,
        Student.__table__,
        Instructor.__table__,
        Vehicle.__table__,
        Route.__table__,
        Course.__table__,
        CourseVersion.__table__,
        CourseEnrolment.__table__,
        Invoice.__table__,
        Payment.__table__,
        InvoiceAdjustment.__table__, CheckoutOrder.__table__,
        SchedulingSettings.__table__,
        RecurringSchedule.__table__,
        Booking.__table__,
        SpecialSessionCapacity.__table__,
        SpecialSession.__table__,
    ]


def _seed_paid_enrolment(db, student_id: int, manager_id: int, *, paid=True):
    course = Course(
        name=f"Course {student_id}",
        category="four_wheeler",
        price=Decimal("100.00"),
        duration_days=30,
        lesson_count=2,
        curriculum="Theory and simulator",
        requirements="",
        additional=False,
        active=True,
    )
    db.add(course)
    db.flush()
    version = CourseVersion(
        course_id=course.id,
        version=1,
        name=course.name,
        category=course.category,
        price=course.price,
        pricing_unit="package",
        duration_days=30,
        lesson_count=2,
        vehicle_categories=["four_wheeler"],
        lesson_types=[
            {"type": "theory", "count": 2, "duration_minutes": 60},
        ],
        included_services=[],
        theory_components=["Classroom theory"],
        simulator_sessions=1,
        prerequisites=[],
        curriculum_items=[],
        curriculum=course.curriculum,
        requirements=course.requirements,
    )
    db.add(version)
    db.flush()
    enrolment = CourseEnrolment(
        student_id=student_id,
        course_id=course.id,
        course_version_id=version.id,
        vehicle_categories=["four_wheeler"],
        purchased_price=Decimal("100.00"),
        purchased_terms={"course_name": course.name},
        credits_total={"simulator": 1, "theory": 2},
        credits_remaining={"simulator": 1, "theory": 2},
        status="active",
        created_by_id=manager_id,
    )
    db.add(enrolment)
    db.flush()
    invoice = Invoice(
        invoice_number=f"INV-{student_id}-{course.id}",
        student_id=student_id,
        course_id=course.id,
        enrolment_id=enrolment.id,
        course_name=course.name,
        category="four_wheeler",
        subtotal=Decimal("100.00"),
        discount_amount=Decimal("0.00"),
        total_amount=Decimal("100.00"),
        tax_amount=Decimal("0.00"),
        supplier_name="FirstGear Driving School",
        source="test",
        total_lessons=2,
        status="paid" if paid else "unpaid",
        credits_issued_at=datetime.now(UTC) if paid else None,
        created_by_id=manager_id,
    )
    db.add(invoice)
    db.flush()
    if paid:
        db.add(
            Payment(
                receipt_number=f"RCT-{student_id}-{course.id}",
                invoice_id=invoice.id,
                student_id=student_id,
                amount=Decimal("100.00"),
                kind="payment",
                method="upi",
                idempotency_key=f"payment-{student_id}-{course.id}",
                recorded_by_id=manager_id,
            )
        )
    db.flush()
    return enrolment


def _window(days=2, hour=10):
    zone = ZoneInfo("Asia/Kolkata")
    day = datetime.now(zone).date() + timedelta(days=days)
    start = datetime.combine(day, time(hour), tzinfo=zone)
    return start, start + timedelta(minutes=30)


def _request(start, end, *, enrolment_id, student_id=None, session_type="simulator"):
    payload = {
        "session_type": session_type,
        "start_at": start.isoformat(),
        "end_at": end.isoformat(),
        "course_enrolment_id": enrolment_id,
    }
    if student_id is not None:
        payload["student_id"] = student_id
    return payload


def test_paid_allowance_is_reserved_and_restored_when_cancelled(special_client):
    client, TestingSession, actor, manager_id, student_id, _other_id = special_client
    with TestingSession() as db:
        enrolment = _seed_paid_enrolment(db, student_id, manager_id)
        # A payment on the first purchase must not unlock a repeat purchase.
        unpaid = CourseEnrolment(
            student_id=student_id, course_id=enrolment.course_id,
            course_version_id=enrolment.course_version_id,
            vehicle_categories=enrolment.vehicle_categories,
            purchased_price=enrolment.purchased_price, purchased_terms=enrolment.purchased_terms,
            credits_total=enrolment.credits_total, credits_remaining=enrolment.credits_total,
            status="active", created_by_id=manager_id,
        )
        db.add(unpaid)
        db.flush()
        enrolment_id, unpaid_id = enrolment.id, unpaid.id
        db.commit()

    actor["user"] = OperationsAccount(
        id=student_id, name="Learner", role="student", active=True
    )
    start, end = _window()
    with TestingSession() as db:
        db.get(OperationsAccount, student_id).active = False
        db.commit()
    suspended = client.post(
        "/api/v1/scheduling/special/sessions",
        json=_request(start, end, enrolment_id=enrolment_id),
    )
    assert suspended.status_code == 409
    with TestingSession() as db:
        db.get(OperationsAccount, student_id).active = True
        db.commit()
    unpaid_response = client.post(
        "/api/v1/scheduling/special/sessions",
        json=_request(start, end, enrolment_id=unpaid_id, session_type="theory"),
    )
    assert unpaid_response.status_code == 409
    assert "fully paid" in unpaid_response.json()["detail"]

    created = client.post(
        "/api/v1/scheduling/special/sessions",
        json=_request(start, end, enrolment_id=enrolment_id),
    )
    assert created.status_code == 201, created.text
    session_id = created.json()["id"]
    with TestingSession() as db:
        saved = db.get(CourseEnrolment, enrolment_id)
        assert saved.credits_remaining["simulator"] == 0
        assert service._booking_conflict(
            db,
            student_id=student_id,
            start_at=start.astimezone(UTC),
            end_at=end.astimezone(UTC),
        )

    learner = actor["user"]
    actor["user"] = OperationsAccount(id=manager_id, name="Manager", role="manager", active=True)
    premature = client.post(f"/api/v1/scheduling/special/sessions/{session_id}/complete")
    assert premature.status_code == 409
    actor["user"] = learner
    cancelled = client.post(
        f"/api/v1/scheduling/special/sessions/{session_id}/cancel"
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    with TestingSession() as db:
        assert db.get(CourseEnrolment, enrolment_id).credits_remaining["simulator"] == 1


def test_special_capacity_is_separate_by_resource_type_and_student_overlap_is_blocked(
    special_client,
):
    client, TestingSession, actor, manager_id, first_id, second_id = special_client
    with TestingSession() as db:
        first = _seed_paid_enrolment(db, first_id, manager_id)
        second = _seed_paid_enrolment(db, second_id, manager_id)
        first_enrolment_id, second_enrolment_id = first.id, second.id
        db.commit()
    actor["user"] = OperationsAccount(
        id=manager_id, name="Manager", role="manager", active=True
    )
    configured = client.put(
        "/api/v1/scheduling/special/capacity",
        json={"simulator_limit": 1, "theory_limit": 2},
    )
    assert configured.status_code == 200, configured.text

    first_start, first_end = _window(hour=10)
    actor["user"] = OperationsAccount(
        id=first_id, name="Learner 1", role="student", active=True
    )
    first_simulator = client.post(
        "/api/v1/scheduling/special/sessions",
        json=_request(first_start, first_end, enrolment_id=first_enrolment_id),
    )
    assert first_simulator.status_code == 201
    actor["user"] = OperationsAccount(
        id=second_id, name="Learner 2", role="student", active=True
    )
    second_simulator = client.post(
        "/api/v1/scheduling/special/sessions",
        json=_request(first_start, first_end, enrolment_id=second_enrolment_id),
    )
    assert second_simulator.status_code == 409
    assert "No simulator resource" in second_simulator.json()["detail"]

    # Theory has its own two-seat cap, independent of the occupied simulator.
    second_start, second_end = _window(hour=11)
    first_theory = client.post(
        "/api/v1/scheduling/special/sessions",
        json=_request(
            second_start,
            second_end,
            enrolment_id=second_enrolment_id,
            session_type="theory",
        ),
    )
    assert first_theory.status_code == 201, first_theory.text
    actor["user"] = OperationsAccount(
        id=first_id, name="Learner 1", role="student", active=True
    )
    second_theory = client.post(
        "/api/v1/scheduling/special/sessions",
        json=_request(
            second_start,
            second_end,
            enrolment_id=first_enrolment_id,
            session_type="theory",
        ),
    )
    assert second_theory.status_code == 201, second_theory.text

    with TestingSession() as db:
        start, end = _window(hour=12)
        vehicle = Vehicle(category="four_wheeler", active=True, plate="CAR-1")
        db.add(vehicle)
        db.flush()
        db.add(
            Booking(
                    student_id=first_id,
                    instructor_id=None,
                    vehicle_id=vehicle.id,
                    category="four_wheeler",
                    start_at=start.astimezone(UTC),
                    end_at=end.astimezone(UTC),
                status="confirmed",
                kind="practical",
            )
        )
        db.commit()
    session_overlap = client.post(
        "/api/v1/scheduling/special/sessions",
        json=_request(
            start,
            end,
            enrolment_id=first_enrolment_id,
            session_type="theory",
        ),
    )
    assert session_overlap.status_code == 409
    assert "overlapping booking" in session_overlap.json()["detail"]


def test_special_capacity_endpoints_are_mounted(special_client):
    client, _TestingSession, actor, manager_id, *_student_ids = special_client
    actor["user"] = OperationsAccount(
        id=manager_id, name="Manager", role="manager", active=True
    )
    paths = client.get("/openapi.json").json()["paths"]
    assert "/api/v1/scheduling/special/sessions" in paths
    assert "/api/v1/scheduling/special/capacity" in paths


def test_special_reservations_have_a_postgres_overlap_constraint():
    ddl = str(CreateTable(SpecialSession.__table__).compile(dialect=postgresql.dialect()))
    assert "EXCLUDE USING gist" in ddl
    assert "tstzrange(start_at, end_at, '[)')" in ddl
    assert "status = 'reserved'" in ddl


@pytest.fixture(scope="module")
def isolated_special_postgres():
    """Use only an explicitly named disposable *_test database, when configured."""
    database_url = os.environ.get("SCHEDULING_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set SCHEDULING_TEST_DATABASE_URL to run PostgreSQL concurrency tests.")
    parsed = make_url(database_url)
    if not parsed.database or not parsed.database.endswith("_test"):
        pytest.fail("SCHEDULING_TEST_DATABASE_URL must point to a database ending in _test.")

    schema = f"special_test_{uuid4().hex}"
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
        Base.metadata.create_all(engine, tables=_special_tables(), checkfirst=False)
        yield engine
    finally:
        engine.dispose()
        with admin_engine.begin() as connection:
            connection.exec_driver_sql(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin_engine.dispose()


def test_simultaneous_students_cannot_exceed_special_resource_capacity(
    isolated_special_postgres,
):
    TestingSession = sessionmaker(
        bind=isolated_special_postgres, autoflush=False, expire_on_commit=False
    )
    with TestingSession() as db:
        manager = OperationsAccount(name="Manager", role="manager", active=True)
        learners = [
            OperationsAccount(name=f"Learner {index}", role="student", active=True)
            for index in range(2)
        ]
        db.add_all([manager, *learners])
        db.flush()
        for learner in learners:
            db.add(Student(id=learner.id, phone=f"555{learner.id:07d}"))
        db.add(SpecialSessionCapacity(id=1, simulator_limit=1, theory_limit=1))
        db.flush()
        enrolments = [
            _seed_paid_enrolment(db, learner.id, manager.id) for learner in learners
        ]
        learner_ids = [learner.id for learner in learners]
        enrolment_ids = [enrolment.id for enrolment in enrolments]
        db.commit()

    start, end = _window()
    barrier = Barrier(2)

    def reserve(student_id, enrolment_id):
        with TestingSession() as db:
            user = OperationsAccount(
                id=student_id,
                name="Learner",
                role="student",
                active=True,
            )
            request = SpecialSessionCreate(
                session_type="simulator",
                start_at=start,
                end_at=end,
                course_enrolment_id=enrolment_id,
            )
            barrier.wait()
            try:
                create_special_session(db, user, request)
                db.commit()
                return 201
            except HTTPException as error:
                db.rollback()
                return error.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(reserve, learner_ids, enrolment_ids)
        )
    assert sorted(results) == [201, 409]
