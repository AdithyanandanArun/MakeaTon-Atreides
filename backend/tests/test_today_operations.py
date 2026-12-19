"""Focused SQLite coverage for the read-only operations projection."""
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401 - register the application's model metadata
from app.api.dependencies import operations_user
from app.db.base import Base
from app.db.session import get_db
from app.modules.fleet.models import Incident, Vehicle, VehicleDocument
from app.modules.identity.models import OperationsAccount
from app.modules.instructors.models import Instructor, InstructorAvailabilityBlock
from app.modules.operations.router import router
from app.modules.scheduling.models import Booking, SchedulingEvent
from app.modules.scheduling.physical import PhysicalReservation
from app.modules.students.models import Student


@pytest.fixture
def world():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    staff = OperationsAccount(name="Staff", role="staff", active=True)
    coach = OperationsAccount(name="Coach", role="instructor", active=True)
    student = OperationsAccount(name="Learner", role="student", active=True)
    db.add_all([staff, coach, student]); db.flush()
    db.add_all([Instructor(id=coach.id, qualifications="", categories=["four_wheeler"], weekdays=[], opens="00:00", closes="23:59", leave=[], active=True), Student(id=student.id, phone="1234567890")])
    vehicle = Vehicle(plate="TEST", category="four_wheeler", active=True)
    db.add(vehicle); db.flush()
    now = datetime.now(UTC)
    booking = Booking(student_id=student.id, instructor_id=coach.id, vehicle_id=vehicle.id, category="four_wheeler", start_at=now-timedelta(minutes=2), end_at=now+timedelta(minutes=30), kind="practical", status="confirmed", journey_state="scheduled")
    db.add(booking); db.flush(); booking.session_id = booking.id
    db.add_all([PhysicalReservation(session_id=booking.id, instructor_id=coach.id, vehicle_id=vehicle.id, start_at=booking.start_at, end_at=booking.end_at, capacity=3, turn_minutes=30, turnaround_minutes=0, active=True), Incident(vehicle_id=vehicle.id, actor_id=staff.id, details="Fault", severity="high"), InstructorAvailabilityBlock(instructor_id=coach.id, start_at=booking.start_at, end_at=booking.end_at, reason="Sick"), VehicleDocument(vehicle_id=vehicle.id, actor_id=staff.id, kind="insurance", reference="test", expires=now.date(), required=True, current=True)])
    db.commit()
    app = FastAPI(); app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[operations_user] = lambda: staff
    with TestClient(app) as client:
        yield db, app, client, booking, student
    db.close(); engine.dispose()


def test_projection_and_committed_event_refresh(world):
    db, app, client, booking, _ = world
    response = client.get("/operations/today")
    assert response.status_code == 200
    body = response.json()
    lesson = body["lessons"][0]
    assert (lesson["seats_taken"], lesson["seats_total"]) == (1, 3)
    assert lesson["affected"] and lesson["overdue_pickups"] == 1
    assert body["vehicles"][0]["breakdown"] and body["instructors"][0]["blocked"]
    assert len(body["expiring_documents"]) == 1
    cursor = body["event_cursor"]
    assert client.get("/operations/today/events", params={"after": cursor}).json()["changed"] is False
    db.add(SchedulingEvent(booking_id=booking.id, event_type="changed", payload={})); db.commit()
    assert client.get("/operations/today/events", params={"after": cursor}).json()["changed"] is True


def test_permissions(world):
    _, app, client, _, student = world
    app.dependency_overrides[operations_user] = lambda: student
    assert client.get("/operations/today").status_code == 403
    assert client.get("/operations/today/events").status_code == 403
