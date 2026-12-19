"""Exercise lead capture, callbacks and profile conversion without PostgreSQL."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dependencies import operations_user as current_user
from app.db.base import Base
from app.db.session import get_db
from app.modules.enquiries.api import router
from app.modules.enquiries.models import Enquiry
from app.modules.identity.models import OperationsAccount as Account
from app.modules.students.models import Student


@pytest.fixture
def enquiry_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as setup_session:
        manager = Account(name="Manager", email="manager@example.test", role="manager", active=True)
        setup_session.add(manager)
        setup_session.commit()
        manager_id = manager.id

    def database_override():
        with factory() as session:
            yield session

    def user_override():
        with factory() as session:
            return session.get(Account, manager_id)

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = database_override
    app.dependency_overrides[current_user] = user_override
    try:
        yield TestClient(app), factory
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_capture_callback_convert_and_report_by_source(enquiry_client):
    client, factory = enquiry_client
    follow_up = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    created = client.post(
        "/enquiries",
        json={"name": "Jordan Lee", "phone": "+1 555 0100", "source": "phone", "follow_up_at": follow_up},
    )
    assert created.status_code == 201
    lead = created.json()
    assert lead["status"] == "open"
    assert lead["source"] == "phone"

    callbacks = client.get("/enquiries/reminders")
    assert callbacks.status_code == 200
    assert [item["id"] for item in callbacks.json()["items"]] == [lead["id"]]

    converted = client.post(f"/enquiries/{lead['id']}/convert", json={"kind": "trial"})
    assert converted.status_code == 200
    assert converted.json()["status"] == "converted"
    assert converted.json()["converted_kind"] == "trial"
    assert converted.json()["converted_student_id"] is not None
    with factory() as session:
        assert session.get(Student, converted.json()["converted_student_id"]) is not None

    report = client.get("/enquiries/conversions/by-source")
    assert report.status_code == 200
    assert report.json() == {
        "total": 1,
        "converted": 1,
        "conversion_rate": 1.0,
        "by_source": [{"source": "phone", "total": 1, "converted": 1, "conversion_rate": 1.0}],
    }
    assert client.post(f"/enquiries/{lead['id']}/convert", json={"kind": "enrolment"}).status_code == 409


def test_enquiry_validates_timezone_and_supports_callback_updates(enquiry_client):
    client, _ = enquiry_client
    invalid = client.post(
        "/enquiries",
        json={"name": "Sam", "phone": "555-0100", "source": "walk_in", "follow_up_at": "2030-01-01T10:00:00"},
    )
    assert invalid.status_code == 422

    created = client.post("/enquiries", json={"name": "Sam", "phone": "555-0100", "source": "walk_in"})
    assert created.status_code == 201
    changed = client.patch(
        f"/enquiries/{created.json()['id']}",
        json={"follow_up_at": "2030-01-01T10:00:00+00:00", "status": "closed"},
    )
    assert changed.status_code == 200
    assert changed.json()["status"] == "closed"
    assert changed.json()["follow_up_at"].startswith("2030-01-01T10:00:00")

    bad_patch = client.patch(f"/enquiries/{created.json()['id']}", json={"name": None})
    assert bad_patch.status_code == 422


def test_enquiry_list_filters_and_requires_staff(enquiry_client):
    client, _ = enquiry_client
    client.post("/enquiries", json={"name": "Walk-in lead", "phone": "555-0101", "source": "walk_in"})
    client.post("/enquiries", json={"name": "Phone lead", "phone": "555-0102", "source": "phone"})
    result = client.get("/enquiries?source=phone&q=Phone")
    assert result.status_code == 200
    assert result.json()["total"] == 1
    assert result.json()["items"][0]["name"] == "Phone lead"

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[current_user] = lambda: type("StudentUser", (), {"id": 8, "role": "student"})()
    try:
        assert TestClient(app).get("/enquiries").status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_multiple_leads_reuse_the_same_student_profile(enquiry_client):
    client, factory = enquiry_client
    first = client.post("/enquiries", json={"name": "Alex Lee", "phone": "+1 555 0100", "source": "referral"}).json()
    first_conversion = client.post(f"/enquiries/{first['id']}/convert", json={"kind": "trial"}).json()
    second = client.post("/enquiries", json={"name": "Alex L.", "phone": "15550100", "source": "website"}).json()
    second_conversion = client.post(f"/enquiries/{second['id']}/convert", json={"kind": "enrolment"}).json()

    assert second_conversion["converted_student_id"] == first_conversion["converted_student_id"]
    with factory() as session:
        assert session.query(Student).count() == 1
        assert session.get(Student, first_conversion["converted_student_id"]).trial_at is not None
        assert session.get(Student, first_conversion["converted_student_id"]).enrolled_at is not None
