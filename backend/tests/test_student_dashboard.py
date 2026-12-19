"""Test Issue #24: unified student dashboard aggregation and strict per-student isolation."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.modules.assessments.models  # noqa: F401
import app.modules.dashboard.models  # noqa: F401
import app.modules.learning.models  # noqa: F401
import app.modules.notifications.models  # noqa: F401
from app.api.learning import UserRole
from learning_auth import create_access_token, learning_session
from app.db.base import Base
from app.db.session import get_db
from app.main import app


@pytest.fixture()
def client(learning_session, ):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        with TestingSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _auth(user_id: str, role: UserRole) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id=user_id, role=role)}"}


def test_student_dashboard_aggregates_all_domains_and_enforces_isolation(client: TestClient):
    manager = _auth("mgr-1", UserRole.MANAGER)
    instructor = _auth("inst-1", UserRole.INSTRUCTOR)
    stu1 = _auth("stu-1", UserRole.STUDENT)
    stu2 = _auth("stu-2", UserRole.STUDENT)

    tomorrow = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    next_week = (datetime.now(UTC) + timedelta(days=7)).isoformat()

    # Sync lifecycle + next booking + credits + upcoming appointment
    sync = client.put(
        "/api/v1/dashboard/students/stu-1/lifecycle",
        headers=manager,
        json={
            "student_name": "Divya Nair",
            "vehicle_category": "four_wheeler",
            "registration_status": "enrolled",
            "documents_status": "pending_review",
            "pending_documents": ["medical_certificate"],
            "learners_licence_status": "verified",
            "learners_licence_number": "KL-07-LL-2026-441",
            "learners_licence_attempts": 1,
            "practical_lessons_completed": 8,
            "practical_lessons_required": 15,
            "driving_test_status": "preparing",
            "assigned_instructor_id": "inst-1",
            "assigned_instructor_name": "Anand Kumar",
            "next_booking": {
                "booking_id": "bk-88",
                "scheduled_at": tomorrow,
                "instructor_id": "inst-1",
                "instructor_name": "Anand Kumar",
                "vehicle_category": "four_wheeler",
                "route_name": "NH Bypass & City Roundabout",
                "pickup_point": "Edappally Metro Gate 2",
                "dropoff_point": "Kakkanad Civil Station",
                "status": "confirmed",
            },
            "credits_summary": {
                "total_credits": 15,
                "used_credits": 8,
                "remaining_credits": 7,
                "amount_paid": 6000.0,
                "amount_due": 2000.0,
                "currency": "INR",
            },
            "upcoming_appointments": [
                {
                    "appointment_type": "driving_test",
                    "scheduled_at": next_week,
                    "location": "Ernakulam RTO Ground",
                    "reference_number": "RTO-2026-991",
                }
            ],
        },
    )
    assert sync.status_code == 200

    # Add 1 assessment + 1 notification
    rubrics = client.get(
        "/api/v1/assessments/rubrics?vehicle_category=four_wheeler", headers=instructor
    ).json()
    client.post(
        "/api/v1/assessments/lessons",
        headers=instructor,
        json={
            "lesson_id": "les-801",
            "lesson_status": "completed",
            "student_id": "stu-1",
            "vehicle_category": "four_wheeler",
            "objectives": "Roundabout lane discipline",
            "weaknesses": ["late indicator"],
            "feedback": "Confident steering; signal 50m earlier before exits.",
            "next_lesson_focus": "Hill start and reverse bay",
            "skill_ratings": [{"rubric_item_id": rubrics[0]["id"], "score": 4}],
        },
    )
    client.post(
        "/api/v1/notifications/events",
        headers=manager,
        json={
            "recipient_user_id": "stu-1",
            "event_type": "lesson_booking",
            "title": "Lesson Confirmed",
            "body": "Pickup at Edappally Metro Gate 2 tomorrow.",
        },
    )

    # stu-1 fetches own dashboard via /dashboard/student
    resp = client.get("/api/v1/dashboard/student", headers=stu1)
    assert resp.status_code == 200
    data = resp.json()
    assert data["student_id"] == "stu-1"
    assert data["student_name"] == "Divya Nair"
    assert data["pending_documents"] == ["medical_certificate"]
    assert data["learners_licence_number"] == "KL-07-LL-2026-441"
    assert data["next_lesson"]["route_name"] == "NH Bypass & City Roundabout"
    assert data["next_lesson"]["pickup_point"] == "Edappally Metro Gate 2"
    assert data["next_lesson"]["dropoff_point"] == "Kakkanad Civil Station"
    assert data["credits"]["remaining_credits"] == 7
    assert data["credits"]["amount_due"] == 2000.0
    assert len(data["upcoming_appointments"]) == 1
    assert data["lesson_counts"]["completed_lessons"] == 8
    assert data["readiness"]["practical_mastery_pct"] == 80.0
    assert len(data["recent_feedback"]) == 1
    assert data["unread_notifications"] == 1

    # Strict per-student isolation: stu-2 CANNOT view stu-1's summary, and /dashboard/student returns stu-2
    assert client.get("/api/v1/dashboard/students/stu-1/summary", headers=stu2).status_code == 403
    stu2_dash = client.get("/api/v1/dashboard/student", headers=stu2)
    assert stu2_dash.status_code == 200
    assert stu2_dash.json()["student_id"] == "stu-2"
    assert stu2_dash.json()["next_lesson"] is None

    # Staff cannot misuse /dashboard/student (must use /students/{id}/summary)
    assert client.get("/api/v1/dashboard/student", headers=instructor).status_code == 403
    assert client.get("/api/v1/dashboard/students/stu-1/summary", headers=instructor).status_code == 200
