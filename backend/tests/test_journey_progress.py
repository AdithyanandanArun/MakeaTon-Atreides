"""Test Issue #27: reusable six-stage journey tracker, progress reports, missing data and repeat attempts."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.modules.assessments.models  # noqa: F401
import app.modules.dashboard.models  # noqa: F401
import app.modules.learning.models  # noqa: F401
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


def test_new_enrolment_missing_data_handled_gracefully(client: TestClient):
    stu_new = _auth("stu-brand-new", UserRole.STUDENT)
    other = _auth("stu-other", UserRole.STUDENT)

    resp = client.get("/api/v1/dashboard/students/stu-brand-new/progress-report", headers=stu_new)
    assert resp.status_code == 200
    data = resp.json()

    assert data["journey"]["total_stages"] == 6
    assert data["journey"]["completed_stages_count"] == 0
    assert data["journey"]["current_stage"] == "registration"
    assert data["journey"]["is_new_enrolment"] is True
    assert data["journey"]["has_missing_lifecycle_data"] is True
    assert len(data["journey"]["stages"]) == 6
    assert len(data["journey"]["pending_actions"]) >= 2
    assert data["theory_chart"] == []
    assert data["assessment_history"] == []
    assert len(data["data_completeness_notes"]) >= 3

    # Student isolation enforced
    assert (
        client.get("/api/v1/dashboard/students/stu-brand-new/journey", headers=other).status_code
        == 403
    )
    assert (
        client.get(
            "/api/v1/dashboard/students/stu-brand-new/progress-report", headers=other
        ).status_code
        == 403
    )


def test_repeat_attempts_charts_and_full_six_stage_completion(client: TestClient):
    manager = _auth("mgr-1", UserRole.MANAGER)
    instructor = _auth("inst-1", UserRole.INSTRUCTOR)
    student = _auth("stu-1", UserRole.STUDENT)

    # Seed 1 theory question + LL mock test and complete 2 attempts (improving score)
    q = client.post(
        "/api/v1/learning/questions",
        headers=instructor,
        json={
            "question_type": "road_sign",
            "prompt": "Meaning of Stop sign?",
            "options": ["Yield", "Complete stop"],
            "correct_option_index": 1,
            "explanation": "Must stop completely.",
            "topic": "road_signs",
        },
    ).json()
    exam = client.post(
        "/api/v1/learning/exams",
        headers=instructor,
        json={
            "title": "LL Mock #1",
            "exam_type": "ll_mock_test",
            "time_limit_minutes": 10,
            "pass_score_pct": 60,
            "question_ids": [q["id"]],
        },
    ).json()

    # Attempt 1 (0%) and Attempt 2 (100%)
    for chosen in (0, 1):
        att = client.post(f"/api/v1/learning/exams/{exam['id']}/attempts", headers=student).json()
        client.post(
            f"/api/v1/learning/attempts/{att['attempt_id']}/submit",
            headers=student,
            json={"answers": [{"question_id": q["id"], "selected_option_index": chosen}]},
        )

    # Record 1 practical assessment + readiness approval
    rubrics = client.get(
        "/api/v1/assessments/rubrics?vehicle_category=four_wheeler", headers=instructor
    ).json()
    client.post(
        "/api/v1/assessments/lessons",
        headers=instructor,
        json={
            "lesson_id": "les-501",
            "lesson_status": "completed",
            "student_id": "stu-1",
            "vehicle_category": "four_wheeler",
            "objectives": "Highway merge & parallel park",
            "weaknesses": ["slope start"],
            "feedback": "Good steering, watch clutch on incline.",
            "test_recommendation": "recommended_for_test",
            "skill_ratings": [{"rubric_item_id": rubrics[0]["id"], "score": 4}],
        },
    )
    client.post(
        "/api/v1/assessments/students/stu-1/readiness",
        headers=instructor,
        json={
            "vehicle_category": "four_wheeler",
            "status": "ready_for_test",
            "rationale": "Cleared pre-test checklist.",
        },
    )

    # Sync lifecycle showing repeat LL attempt (verified) and failed driving test attempt #2
    sync = client.put(
        "/api/v1/dashboard/students/stu-1/lifecycle",
        headers=manager,
        json={
            "student_name": "Arjun Menon",
            "vehicle_category": "four_wheeler",
            "registration_status": "enrolled",
            "documents_status": "verified",
            "learners_licence_status": "verified",
            "learners_licence_attempts": 2,
            "practical_lessons_completed": 15,
            "practical_lessons_required": 15,
            "driving_test_status": "failed",
            "driving_test_attempts": 2,
            "driving_test_last_result": "fail",
            "licence_issued": False,
        },
    )
    assert sync.status_code == 200

    report = client.get(
        "/api/v1/dashboard/students/stu-1/progress-report", headers=student
    ).json()
    stages_by_key = {s["key"]: s for s in report["journey"]["stages"]}
    assert stages_by_key["registration"]["status"] == "completed"
    assert stages_by_key["documents"]["status"] == "completed"
    assert stages_by_key["learners_licence"]["status"] == "completed"
    assert stages_by_key["learners_licence"]["is_repeat_attempt"] is True
    assert stages_by_key["practical_training"]["status"] == "completed"
    assert stages_by_key["driving_test"]["status"] == "attention_needed"
    assert stages_by_key["driving_test"]["is_repeat_attempt"] is True
    assert report["journey"]["current_stage"] == "driving_test"

    assert len(report["theory_chart"]) == 2
    assert report["theory_chart"][0]["score_pct"] == 0.0
    assert report["theory_chart"][1]["score_pct"] == 100.0
    assert len(report["skill_chart"]) == 6
    assert len(report["assessment_history"]) == 1
    assert report["readiness"]["recommended_for_driving_test"] is True
    assert report["lesson_counts"]["completed_lessons"] == 15

    # Now student passes driving test on attempt #3 and licence is issued -> 100% journey complete!
    client.put(
        "/api/v1/dashboard/students/stu-1/lifecycle",
        headers=manager,
        json={
            "student_name": "Arjun Menon",
            "vehicle_category": "four_wheeler",
            "registration_status": "enrolled",
            "documents_status": "verified",
            "learners_licence_status": "verified",
            "learners_licence_attempts": 2,
            "practical_lessons_completed": 16,
            "practical_lessons_required": 15,
            "driving_test_status": "passed",
            "driving_test_attempts": 3,
            "driving_test_last_result": "pass",
            "licence_issued": True,
            "licence_number": "KL-07-2026-0098123",
        },
    )
    final_journey = client.get("/api/v1/dashboard/students/stu-1/journey", headers=student).json()
    assert final_journey["completed_stages_count"] == 6
    assert final_journey["overall_journey_pct"] == 100.0
    assert final_journey["pending_actions"] == []
