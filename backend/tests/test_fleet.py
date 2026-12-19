"""Exercise fleet management and its shared scheduling-booking integration."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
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
from app.modules.identity.models import OperationsAccount as Account
from app.modules.instructors.models import Instructor  # noqa: F401
from app.modules.notifications.models import Notification
from app.modules.reports.models import Expense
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
        "/api/v1/fleet/vehicles",
        json={"plate": "kl-01-ab-1234", "category": "two_wheeler"},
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
    deactivated = client.patch(
        f"/api/v1/fleet/vehicles/{vehicle_id}", json={"active": False}
    )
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


FLEET = "/api/v1/fleet"


def _car(client, plate="MH-12-0001"):
    result = client.post(
        f"{FLEET}/vehicles",
        json={
            "plate": plate,
            "category": "four_wheeler",
            "model": "Swift",
            "dual_control": True,
        },
    )
    assert result.status_code == 201, result.text
    return result.json()["id"]


def test_documents_renewal_blocks_expired_reservations_and_preserves_history(
    fleet_client,
):
    client, user, _ = fleet_client
    vehicle_id = _car(client)
    now = datetime.now(UTC)
    record = {
        "vehicle_id": vehicle_id,
        "kind": "Insurance",
        "reference": "POL-14",
        "expires": (now - timedelta(days=1)).date().isoformat(),
    }
    assert client.post(f"{FLEET}/documents", json=record).status_code == 201
    assert client.get(f"{FLEET}/availability").json() == []
    assert client.get(f"{FLEET}/alerts").json()[0]["kind"] == "insurance"
    booking = {
        "vehicle_id": vehicle_id,
        "start_at": (now + timedelta(days=1)).isoformat(),
        "end_at": (now + timedelta(days=1, hours=1)).isoformat(),
        "kind": "test",
    }
    assert client.post(f"{FLEET}/bookings", json=booking).status_code == 409
    record.update(
        expires=(now + timedelta(days=40)).date().isoformat(), reference="POL-15"
    )
    assert client.post(f"{FLEET}/documents", json=record).status_code == 201
    assert client.get(f"{FLEET}/alerts").json() == []
    assert client.post(f"{FLEET}/bookings", json=booking).status_code == 201
    docs = client.get(f"{FLEET}/operations?vehicle_id={vehicle_id}").json()["documents"]
    assert [row["current"] for row in docs] == [True, False]
    user.role = "student"
    assert client.post(f"{FLEET}/documents", json=record).status_code == 403
    assert client.get(f"{FLEET}/operations?vehicle_id={vehicle_id}").status_code == 403


def test_incident_locks_vehicle_reassigns_without_duplicate_booking_and_notifies(
    fleet_client,
):
    client, user, sessions = fleet_client
    original = _car(client)
    replacement = _car(client, "MH-12-0002")
    busy = _car(client, "MH-12-0003")
    start = datetime.now(UTC) + timedelta(days=2)
    with sessions() as db:
        db.add(Account(id=1, name="Manager", role="manager", active=True))
        for vid in (original, busy):
            db.add(
                Booking(
                    vehicle_id=vid,
                    instructor_id=vid + 2,
                    student_id=vid + 10,
                    start_at=start,
                    end_at=start + timedelta(hours=1),
                    kind="test",
                    status="confirmed",
                    category="four_wheeler",
                )
            )
        db.commit()
    data = {"vehicle_id": original, "details": "Misfiring engine"}
    incident = client.post(f"{FLEET}/incidents", json=data)
    assert incident.status_code == 201, incident.text
    assert client.post(f"{FLEET}/incidents", json=data).status_code == 409
    assert (
        client.patch(f"{FLEET}/vehicles/{original}", json={"active": True}).status_code
        == 409
    )
    url = f"{FLEET}/incidents/{incident.json()['id']}"
    detail = client.get(f"{FLEET}/operations?vehicle_id={original}").json()
    assert not detail["vehicle"]["active"]
    assert len(detail["affected"]) == 1
    booking_id = detail["affected"][0]["id"]
    for vid, code in [(busy, 409), (replacement, 200), (replacement, 409)]:
        r = client.post(
            url + "/reassign", json={"booking_id": booking_id, "vehicle_id": vid}
        )
        assert r.status_code == code, r.text
    with sessions() as db:
        assert db.get(Booking, booking_id).vehicle_id == replacement
        assert set(db.scalars(select(Notification.recipient_user_id))) == {
            "1",
            "3",
            "11",
        }
    user.role = "instructor"
    assert (
        client.post(url + "/resolve", json={"details": "Repaired"}).status_code == 403
    )
    user.role = "manager"
    assert (
        client.post(url + "/resolve", json={"details": "Repaired"}).status_code == 200
    )
    assert client.get(f"{FLEET}/operations?vehicle_id={original}").json()["vehicle"][
        "active"
    ]


def test_fines_require_investigation_and_expenses_reconcile_once(fleet_client):
    client, user, sessions = fleet_client
    vehicle_id = _car(client)
    now = datetime.now(UTC)
    fine = {
        "vehicle_id": vehicle_id,
        "violation_at": (now - timedelta(hours=2)).isoformat(),
        "details": "Parking",
        "amount": "400.50",
        "reference": "CH-1",
    }
    usage = {
        "vehicle_id": vehicle_id,
        "driver": "Priya",
        "start_km": 50,
        "end_km": 75,
        "start_at": (now - timedelta(hours=3)).isoformat(),
        "end_at": (now - timedelta(hours=1)).isoformat(),
    }
    assert client.post(f"{FLEET}/usage", json=usage).status_code == 201
    assert client.post(f"{FLEET}/usage", json=usage).status_code == 409
    result = client.post(f"{FLEET}/fines", json=fine)
    assert result.status_code == 201
    assert result.json()["driver"] is None
    assert client.post(f"{FLEET}/fines", json=fine).status_code == 409
    url = f"{FLEET}/fines/{result.json()['id']}"
    assert client.get(url + "/candidates").json()[0]["driver"] == "Priya"
    resolution = {
        "driver": "Priya",
        "details": "Verified attendance and CCTV",
        "paid": True,
    }
    assert client.post(url + "/resolve", json=resolution).status_code == 200
    assert client.post(url + "/resolve", json=resolution).status_code == 409
    fuel = {
        "vehicle_id": vehicle_id,
        "category": "fuel",
        "unit_price": 105,
        "litres": 4.5,
        "odometer": 75,
        "details": "Petrol",
        "amount": 472,
    }
    assert client.post(f"{FLEET}/expenses", json=fuel).status_code == 422
    fuel["amount"] = 472.5
    assert client.post(f"{FLEET}/expenses", json=fuel).status_code == 201
    result = client.get(f"{FLEET}/operations?vehicle_id={vehicle_id}").json()
    assert result["total"] == 873 and result["by_category"] == {
        "fuel": 472.5,
        "fine": 400.5,
    }
    assert result["cost_per_recorded_km"] == 34.92
    assert result["cost_per_lesson"] is None
    with sessions() as db:
        assert sum(db.scalars(select(Expense.amount))) == Decimal(873)
    user.role = "student"
    assert client.get(url + "/candidates").status_code == 403


def test_policy_blocks_missing_and_overrides_optional_expired_documents(fleet_client):
    from fastapi import HTTPException

    from app.modules.fleet.service import document_limits
    from app.modules.scheduling.service import _validate_resources

    client, user, sessions = fleet_client
    vehicle_id = _car(client)
    rule = {"category": "four_wheeler", "kind": "Fitness", "required": True}
    assert client.post(f"{FLEET}/requirements", json=rule).status_code == 200
    assert client.get(f"{FLEET}/availability").json() == []
    now = datetime.now(UTC)
    expires = (now + timedelta(days=3)).date()
    data = {
        "vehicle_id": vehicle_id,
        "kind": "FITNESS",
        "required": False,
        "reference": "ABC",
        "expires": expires.isoformat(),
    }
    assert client.post(f"{FLEET}/documents", json=data).status_code == 201
    assert len(client.get(f"{FLEET}/availability").json()) == 1
    with sessions() as db:
        assert dict(db.execute(document_limits()).all())[vehicle_id] == expires
        common = {
            "db": db,
            "kind": "test",
            "category": "four_wheeler",
            "student_id": None,
            "instructor_id": None,
            "vehicle_id": vehicle_id,
            "route_id": None,
            "pickup": None,
            "dropoff": None,
        }
        assert _validate_resources(
            **common, start_at=now, end_at=now + timedelta(hours=1)
        ) == (vehicle_id, None)
        with pytest.raises(HTTPException) as failure:
            _validate_resources(
                **common,
                start_at=now + timedelta(days=4),
                end_at=now + timedelta(days=5),
            )
        assert failure.value.status_code in (404, 409)
    user.role = "staff"
    assert client.post(f"{FLEET}/requirements", json=rule).status_code == 403


def test_audited_correction_changes_one_expense_and_keeps_prior_values(fleet_client):
    client, user, sessions = fleet_client
    vehicle_id = _car(client)
    service = {
        "vehicle_id": vehicle_id,
        "category": "maintenance",
        "amount": 1300,
        "details": "Oil change",
        "reference": "SERVICE-2",
        "parts": 800,
        "labour": 200,
        "next_due": (datetime.now(UTC) + timedelta(days=12)).date().isoformat(),
    }
    created = client.post(f"{FLEET}/expenses", json=service)
    assert created.status_code == 201
    assert client.post(f"{FLEET}/expenses", json=service).status_code == 409
    assert client.get(f"{FLEET}/alerts").json()[0]["source"] == "expense"
    url = f"{FLEET}/expenses/{created.json()['id']}/correct"
    correction = {
        "amount": 1000,
        "reason": "Transcription error",
        "details": "Oil change",
    }
    user.role = "staff"
    assert client.post(url, json=correction).status_code == 403
    user.role = "manager"
    assert client.post(url, json=correction).status_code == 200
    result = client.get(f"{FLEET}/operations?vehicle_id={vehicle_id}").json()
    assert result["total"] == 1000
    assert result["corrections"][0]["original_amount"] == 1300
    with sessions() as db:
        assert db.scalars(select(Expense.amount)).all() == [Decimal(1000)]


def test_vehicle_profile_is_atomic_and_manager_controlled(fleet_client):
    import base64
    from io import BytesIO

    from PIL import Image

    client, user, _ = fleet_client
    path = "/api/v1/fleet/vehicles"
    buf = BytesIO()
    Image.new("RGB", (30, 20), "red").save(buf, "PNG")
    photo = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    stats = {"rating": 0, "mileage": 17.4, "odometer": 41000}
    result = client.post(path, json={"plate": "CAR-99", "category": "four_wheeler",
                                     "photo_data": photo, "reported_stats": stats})
    assert result.status_code == 201
    record = result.json()
    url = f"{path}/{record['id']}"
    assert record["reported_stats"] == stats and "photo_data" not in record
    assert Image.open(BytesIO(client.get(url + "/photo").content)).format == "JPEG"
    user.role = "student"
    assert client.get(url + "/photo").status_code == 403
    user.role = "staff"
    assert client.patch(url, json={"photo_data": None}).status_code == 403
    assert client.patch(url, json={"reported_stats": stats}).status_code == 403
    user.role = "manager"
    for bad in ({"rating": 5.1}, {"mileage": 0}, {"odometer": -1}):
        assert client.patch(url, json={"reported_stats": bad}).status_code == 422
    assert client.patch(url, json={"model": "bad", "photo_data": "invalid"}).status_code == 422
    saved = client.patch(url, json={"active": False}).json()
    assert saved["photo_version"] == record["photo_version"] and saved["reported_stats"] == stats
    assert saved["model"] is None
    assert client.patch(url, json={"photo_data": photo}).json()["photo_version"] != record["photo_version"]
    assert client.patch(url, json={"photo_data": None, "reported_stats": None}).json()["reported_stats"] is None
    assert client.get(url + "/photo").status_code == 404
