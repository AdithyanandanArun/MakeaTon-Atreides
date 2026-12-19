"""Test Issue #25: instructor learning dashboard, permissions, timetable links and cross-instructor handover."""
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


def _auth(user_id: str, role: UserRole, full_name: str | None = None) -> dict[str, str]:
    token = create_access_token(user_id=user_id, role=role, full_name=full_name or user_id)
    return {"Authorization": f"Bearer {token}"}


def test_instructor_permissions_and_cross_instructor_handover(client: TestClient):
    manager = _auth("mgr-1", UserRole.MANAGER, "Priya Manager")
    tech = _auth("tech-1", UserRole.TECHNICAL_STAFF)
    inst_a = _auth("inst-a", UserRole.INSTRUCTOR, "Anand Kumar")
    inst_b = _auth("inst-b", UserRole.INSTRUCTOR, "Meera Nair")
    inst_c = _auth("inst-c", UserRole.INSTRUCTOR, "Unassigned Instructor")
    student = _auth("stu-1", UserRole.STUDENT)

    # 1. Students and technical staff cannot access instructor dashboard
    assert client.get("/api/v1/dashboard/instructor", headers=student).status_code == 403
    assert client.get("/api/v1/dashboard/instructor", headers=tech).status_code == 403

    # 2. Instructor A teaches stu-1 and records prior lesson feedback & weaknesses
    rubrics = client.get(
        "/api/v1/assessments/rubrics?vehicle_category=four_wheeler", headers=inst_a
    ).json()
    slope_id = next(r["id"] for r in rubrics if r["code"] == "4w_slope_start")
    assert (
        client.post(
            "/api/v1/assessments/lessons",
            headers=inst_a,
            json={
                "lesson_id": "les-handover-1",
                "lesson_status": "completed",
                "student_id": "stu-1",
                "vehicle_category": "four_wheeler",
                "objectives": "Hill starts and lane merges",
                "weaknesses": ["slope rollback", "late blind-spot check"],
                "feedback": "Needs extra practice holding clutch bite point on slopes.",
                "next_lesson_focus": "Repeat slope start drill with handbrake",
                "test_recommendation": "needs_more_practice",
                "skill_ratings": [{"rubric_item_id": slope_id, "score": 2}],
            },
        ).status_code
        == 201
    )

    # 3. Operations reassigns stu-1 to Instructor B with an upcoming scheduled lesson
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    assert (
        client.put(
            "/api/v1/dashboard/students/stu-1/lifecycle",
            headers=manager,
            json={
                "student_name": "Kiran Raj",
                "vehicle_category": "four_wheeler",
                "registration_status": "enrolled",
                "documents_status": "verified",
                "learners_licence_status": "verified",
                "practical_lessons_completed": 5,
                "practical_lessons_required": 15,
                "assigned_instructor_id": "inst-b",
                "assigned_instructor_name": "Meera Nair",
                "next_booking": {
                    "booking_id": "bk-502",
                    "scheduled_at": tomorrow,
                    "instructor_id": "inst-b",
                    "instructor_name": "Meera Nair",
                    "vehicle_category": "four_wheeler",
                    "route_name": "Hill Climb Practice Loop",
                    "pickup_point": "Vyttila Hub",
                    "dropoff_point": "Vyttila Hub",
                    "status": "confirmed",
                },
            },
        ).status_code
        == 200
    )

    # 4. Instructor B sees stu-1 on dashboard + timetable links + other-instructor handover count
    dash_b = client.get("/api/v1/dashboard/instructor", headers=inst_b)
    assert dash_b.status_code == 200
    bdata = dash_b.json()
    assert bdata["assigned_students_count"] == 1
    card = bdata["assigned_students"][0]
    assert card["student_id"] == "stu-1"
    assert card["other_instructors_feedback_count"] == 1
    assert "slope rollback" in card["recurring_weaknesses"]
    assert card["action_links"]["assessment_url"] == "/assessments?student_id=stu-1&vehicle_category=four_wheeler&lesson_id=bk-502"
    assert card["action_links"]["assign_resource_url"] == "/learning/manage?student_id=stu-1"
    assert card["action_links"]["readiness_url"] == "/assessments?student_id=stu-1&vehicle_category=four_wheeler#readiness"

    assert len(bdata["upcoming_timetable"]) == 1
    assert bdata["upcoming_timetable"][0]["route_name"] == "Hill Climb Practice Loop"
    assert bdata["upcoming_timetable"][0]["pickup_point"] == "Vyttila Hub"

    # 5. Instructor B loads handover dossier -> sees Instructor A's feedback explicitly separated!
    handover_b = client.get(
        "/api/v1/dashboard/instructor/students/stu-1/handover", headers=inst_b
    )
    assert handover_b.status_code == 200
    hdata = handover_b.json()
    assert len(hdata["prior_lesson_history"]) == 1
    assert len(hdata["feedback_from_other_instructors"]) == 1
    assert hdata["feedback_from_other_instructors"][0]["instructor_name"] == "Anand Kumar"
    assert "Slope / Hill Start Control" in hdata["weak_skills"]

    # 6. Prior Instructor A can still inspect handover, but unrelated Instructor C is DENIED (403)!
    assert (
        client.get("/api/v1/dashboard/instructor/students/stu-1/handover", headers=inst_a).status_code
        == 200
    )
    assert (
        client.get("/api/v1/dashboard/instructor/students/stu-1/handover", headers=inst_c).status_code
        == 403
    )

    # 7. Instructor A cannot view Instructor B's roster (403), while Manager CAN (200)!
    assert client.get("/api/v1/dashboard/instructors/inst-b", headers=inst_a).status_code == 403
    assert client.get("/api/v1/dashboard/instructors/inst-b", headers=manager).status_code == 200
