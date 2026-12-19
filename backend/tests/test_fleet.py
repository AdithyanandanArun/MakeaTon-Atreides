"""Exercise fleet management and its shared scheduling-booking integration."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dependencies import operations_user as current_user
from app.db.base import Base
from app.db.session import get_db
from app.modules.fleet.api import router
from app.modules.fleet.models import Vehicle
from app.modules.identity.models import OperationsAccount as Account  # noqa: F401 - registers booking FK targets
from app.modules.instructors.models import Instructor  # noqa: F401
from app.modules.routes.models import Route  # noqa: F401
from app.modules.scheduling.models import Booking
from app.modules.students.models import Student  # noqa: F401


@pytest.fixture
def fleet_client():
    """Use an isolated SQLite database; never depend on the shared PostgreSQL DB."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_sessions = sessionmaker(bind=engine, expire_on_commit=False)
    user = SimpleNamespace(id=1, role="manager")
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")

    def test_database():
        with test_sessions() as session:
            yield session

    def test_user():
        return user

    app.dependency_overrides[get_db] = test_database
    app.dependency_overrides[current_user] = test_user
    with TestClient(app) as client:
        yield client, user, test_sessions
    app.dependency_overrides.clear()
    Base.metadata.drop_all(engine)
    engine.dispose()


def test_vehicles_reservations_and_availability_share_booking_ledger(fleet_client):
    client, _user, test_sessions = fleet_client

    created = client.post(
        "/api/v1/fleet/vehicles", json={"plate": "kl-01-ab-1234", "category": "two_wheeler"}
    )
    assert created.status_code == 201
    vehicle = created.json()
    assert vehicle == {
        "id": vehicle["id"],
        "plate": "KL-01-AB-1234",
        "category": "two_wheeler",
        "active": True,
    }

    payload = {
        "vehicle_id": vehicle["id"],
        "kind": "maintenance",
        "start_at": "2027-02-03T10:00:00Z",
        "end_at": "2027-02-03T11:00:00Z",
        "pickup": None,
        "dropoff": None,
    }
    reserved = client.post("/api/v1/fleet/bookings", json=payload)
    assert reserved.status_code == 201
    booking = reserved.json()
    assert booking["kind"] == "maintenance"
    assert booking["category"] == "two_wheeler"
    assert booking["student_id"] is None
    assert booking["instructor_id"] is None
    assert booking["route_id"] is None

    with test_sessions() as session:
        stored = session.scalar(select(Booking).where(Booking.id == booking["id"]))
        assert stored is not None
        assert stored.vehicle_id == vehicle["id"]

    busy = client.get(
        "/api/v1/fleet/availability",
        params={
            "category": "two_wheeler",
            "start_at": "2027-02-03T10:30:00Z",
            "end_at": "2027-02-03T11:30:00Z",
        },
    )
    assert busy.status_code == 200
    assert busy.json() == []

    # Adjacent half-open ranges are available; they do not conflict.
    adjacent = client.get(
        "/api/v1/fleet/availability",
        params={
            "category": "two_wheeler",
            "start_at": "2027-02-03T11:00:00Z",
            "end_at": "2027-02-03T12:00:00Z",
        },
    )
    assert adjacent.status_code == 200
    assert [item["id"] for item in adjacent.json()] == [vehicle["id"]]

    conflict = client.post(
        "/api/v1/fleet/bookings",
        json={**payload, "kind": "test", "start_at": "2027-02-03T10:45:00Z"},
    )
    assert conflict.status_code == 409

    calendar = client.get("/api/v1/fleet/bookings?page=1&page_size=10")
    assert calendar.status_code == 200
    assert calendar.json()["total"] == 1
    assert calendar.json()["items"][0]["id"] == booking["id"]


def test_vehicle_validation_permissions_and_inactive_reservations(fleet_client):
    client, user, _test_sessions = fleet_client
    invalid = client.post(
        "/api/v1/fleet/vehicles", json={"plate": "AB-12", "category": "car"}
    )
    assert invalid.status_code == 422

    created = client.post(
        "/api/v1/fleet/vehicles", json={"plate": "AB-12", "category": "four_wheeler"}
    )
    assert created.status_code == 201
    vehicle_id = created.json()["id"]
    deactivated = client.patch(f"/api/v1/fleet/vehicles/{vehicle_id}", json={"active": False})
    assert deactivated.status_code == 200

    blocked = client.post(
        "/api/v1/fleet/bookings",
        json={
            "vehicle_id": vehicle_id,
            "kind": "test",
            "start_at": "2027-02-03T10:00:00Z",
            "end_at": "2027-02-03T11:00:00Z",
        },
    )
    assert blocked.status_code == 409

    user.role = "student"
    denied = client.post(
        "/api/v1/fleet/vehicles", json={"plate": "CD-34", "category": "four_wheeler"}
    )
    assert denied.status_code == 403
