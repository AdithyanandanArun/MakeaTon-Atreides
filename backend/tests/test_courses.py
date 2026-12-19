"""Course versions preserve purchased terms and enforce configured prerequisites."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dependencies import operations_user
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.modules.courses.models import Course, CourseEnrolment, CourseVersion
from app.modules.identity.models import OperationsAccount
from app.modules.students.models import Registration, Student


@pytest.fixture
def course_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [
        OperationsAccount.__table__,
        Student.__table__,
        Registration.__table__,
        Course.__table__,
        CourseVersion.__table__,
        CourseEnrolment.__table__,
    ]
    Base.metadata.create_all(engine, tables=tables)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with TestingSession() as db:
        manager = OperationsAccount(name="Manager", role="manager", active=True)
        learner = OperationsAccount(name="Learner", role="student", active=True)
        other_learner = OperationsAccount(name="Other learner", role="student", active=True)
        db.add_all([manager, learner, other_learner])
        db.flush()
        db.add_all([
            Student(id=learner.id, phone="+919876543210"),
            Student(id=other_learner.id, phone="+919876543211"),
        ])
        db.commit()
        manager_id, learner_id, other_learner_id = manager.id, learner.id, other_learner.id

    actor = {"user": None}

    def override_get_db():
        with TestingSession() as session:
            yield session

    def override_operations_user():
        return actor["user"]

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[operations_user] = override_operations_user
    try:
        with TestClient(app) as client:
            yield client, TestingSession, actor, manager_id, learner_id, other_learner_id
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(operations_user, None)
        Base.metadata.drop_all(engine, tables=list(reversed(tables)))
        engine.dispose()


def test_course_revisions_and_enrolment_keep_purchased_terms(course_client):
    client, TestingSession, actor, manager_id, learner_id, other_learner_id = course_client
    actor["user"] = OperationsAccount(id=manager_id, name="Manager", role="manager", active=True)
    course_data = {
        "name": "City car learner",
        "category": "four_wheeler",
        "price": "7500.00",
        "duration_days": 30,
        "lesson_count": 4,
        "curriculum": "City driving fundamentals",
        "requirements": "Approved registration",
        "lesson_types": [
            {"type": "practical", "count": 4, "duration_minutes": 45},
            {"type": "theory", "count": 2, "duration_minutes": 60},
        ],
        "included_services": ["Home pickup"],
        "prerequisites": ["approved_registration"],
    }
    created = client.post("/api/v1/courses", json=course_data)
    assert created.status_code == 200, created.text
    course = created.json()
    course_id = course["id"]
    assert course["current_version"]["version"] == 1

    gate = client.get(
        f"/api/v1/courses/{course_id}/eligibility", params={"student_id": learner_id}
    )
    assert gate.status_code == 200
    assert gate.json()["eligible"] is False
    assert gate.json()["requirements"][0]["key"] == "approved_registration"

    purchase = client.post(
        "/api/v1/courses/enrolments",
        json={"student_id": learner_id, "course_id": course_id},
    )
    assert purchase.status_code == 409
    assert "Approved four wheeler registration is required." in purchase.json()["error"]["message"]["reasons"]

    with TestingSession() as db:
        db.add(Registration(
            student_id=learner_id,
            category="four_wheeler",
            status="approved",
            course_id=course_id,
        ))
        db.commit()

    assert client.get(
        f"/api/v1/courses/{course_id}/eligibility", params={"student_id": learner_id}
    ).json()["eligible"] is True
    purchased = client.post(
        "/api/v1/courses/enrolments",
        json={"student_id": learner_id, "course_id": course_id},
    )
    assert purchased.status_code == 201, purchased.text
    original = purchased.json()
    assert Decimal(original["purchased_price"]) == Decimal("7500.00")
    assert original["purchased_terms"]["course_version"] == 1
    assert original["credits_total"] == {"four_wheeler:practical": 4, "theory": 2}
    assert original["credits_remaining"] == original["credits_total"]

    revised = client.put(
        f"/api/v1/courses/{course_id}",
        json={
            **course_data,
            "price": "8200.00",
            "lesson_count": 6,
            "lesson_types": [
                {"type": "practical", "count": 6, "duration_minutes": 45},
                {"type": "theory", "count": 2, "duration_minutes": 60},
            ],
        },
    )
    assert revised.status_code == 200, revised.text
    assert revised.json()["current_version"]["version"] == 2
    versions = client.get(f"/api/v1/courses/{course_id}/versions")
    assert [row["version"] for row in versions.json()] == [2, 1]

    actor["user"] = OperationsAccount(id=learner_id, name="Learner", role="student", active=True)
    refreshed = client.get(f"/api/v1/courses/enrolments/{original['id']}")
    assert refreshed.status_code == 200
    assert Decimal(refreshed.json()["purchased_price"]) == Decimal("7500.00")
    assert refreshed.json()["purchased_terms"]["course_version"] == 1
    assert refreshed.json()["credits_remaining"] == {"four_wheeler:practical": 4, "theory": 2}
    assert client.get(
        "/api/v1/courses/enrolments", params={"student_id": other_learner_id}
    ).status_code == 403


def test_course_configuration_rejects_category_mismatch(course_client):
    client, _, actor, manager_id, _, _ = course_client
    actor["user"] = OperationsAccount(id=manager_id, name="Manager", role="manager", active=True)
    response = client.post("/api/v1/courses", json={
        "name": "Two wheeler package",
        "category": "two_wheeler",
        "price": 3500,
        "duration_days": 30,
        "lesson_count": 10,
        "vehicle_categories": ["four_wheeler"],
    })
    assert response.status_code == 422


def test_combined_course_purchases_keep_vehicle_credits_independent(course_client):
    client, _, actor, manager_id, learner_id, _ = course_client
    actor["user"] = OperationsAccount(id=manager_id, name="Manager", role="manager", active=True)
    course = client.post("/api/v1/courses", json={
        "name": "Combined practice",
        "category": "combined",
        "price": 9000,
        "duration_days": 30,
        "lesson_count": 10,
        "lesson_types": [{"type": "practical", "count": 10, "duration_minutes": 45}],
    })
    assert course.status_code == 200, course.text

    actor["user"] = OperationsAccount(id=learner_id, name="Learner", role="student", active=True)
    enrolments = []
    for category in ("two_wheeler", "four_wheeler"):
        response = client.post("/api/v1/courses/enrolments", json={
            "student_id": learner_id,
            "course_id": course.json()["id"],
            "vehicle_categories": [category],
        })
        assert response.status_code == 201, response.text
        enrolments.append(response.json())

    assert enrolments[0]["id"] != enrolments[1]["id"]
    assert enrolments[0]["credits_remaining"] == {"two_wheeler:practical": 10}
    assert enrolments[1]["credits_remaining"] == {"four_wheeler:practical": 10}


def test_per_lesson_pricing_preserves_unit_and_total(course_client):
    client, _, actor, manager_id, learner_id, _ = course_client
    actor["user"] = OperationsAccount(id=manager_id, name="Manager", role="manager", active=True)
    response = client.post("/api/v1/courses", json={
        "name": "Three refresher sessions", "category": "four_wheeler",
        "price": "699.99", "pricing_unit": "per_lesson", "duration_days": 14, "lesson_count": 3,
    })
    assert response.status_code == 200, response.text
    purchase = client.post("/api/v1/courses/enrolments", json={
        "course_id": response.json()["id"], "student_id": learner_id,
    })
    assert purchase.status_code == 201, purchase.text
    assert Decimal(purchase.json()["purchased_price"]) == Decimal("2099.97")
    assert Decimal(purchase.json()["purchased_terms"]["price"]) == Decimal("699.99")
