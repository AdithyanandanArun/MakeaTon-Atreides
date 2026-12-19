"""Test Issue #23: 2W/4W rubrics, per-lesson assessments, instructor handover, and separate mastery vs readiness."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from learning_auth import create_access_token, learning_session  # noqa: F401
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.modules.assessments.models  # noqa: F401
from app.api.learning import UserRole
from app.db.base import Base
from app.db.session import get_db
from app.main import app


@pytest.fixture()
def client(learning_session, ):  # noqa: F811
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


def test_rubrics_seeded_and_completed_lesson_validation(client: TestClient):
    inst_a = _auth("inst-a", UserRole.INSTRUCTOR, "Anand Kumar")
    student = _auth("stu-1", UserRole.STUDENT)

    rubrics_2w = client.get("/api/v1/assessments/rubrics?vehicle_category=two_wheeler", headers=inst_a)
    rubrics_4w = client.get("/api/v1/assessments/rubrics?vehicle_category=four_wheeler", headers=inst_a)
    assert rubrics_2w.status_code == 200
    assert rubrics_4w.status_code == 200
    assert len(rubrics_2w.json()) == 5
    assert len(rubrics_4w.json()) == 6

    skill_4w = rubrics_4w.json()[0]["id"]
    skill_2w = rubrics_2w.json()[0]["id"]

    # Student cannot submit lesson assessments
    assert (
        client.post(
            "/api/v1/assessments/lessons",
            headers=student,
            json={
                "lesson_id": "les-1",
                "lesson_status": "completed",
                "student_id": "stu-1",
                "vehicle_category": "four_wheeler",
                "objectives": "Clutch control",
                "feedback": "Nice",
                "skill_ratings": [{"rubric_item_id": skill_4w, "score": 4}],
            },
        ).status_code
        == 403
    )

    # Non-completed lesson rejected with 422
    not_done = client.post(
        "/api/v1/assessments/lessons",
        headers=inst_a,
        json={
            "lesson_id": "les-pending",
            "lesson_status": "scheduled",
            "student_id": "stu-1",
            "vehicle_category": "four_wheeler",
            "objectives": "Clutch control",
            "feedback": "Not yet done",
            "skill_ratings": [{"rubric_item_id": skill_4w, "score": 3}],
        },
    )
    assert not_done.status_code == 422

    # Category mismatch (rating 2W skill inside 4W assessment) rejected with 422
    mismatch = client.post(
        "/api/v1/assessments/lessons",
        headers=inst_a,
        json={
            "lesson_id": "les-mismatch",
            "lesson_status": "completed",
            "student_id": "stu-1",
            "vehicle_category": "four_wheeler",
            "objectives": "Mix test",
            "feedback": "Wrong rubric category",
            "skill_ratings": [{"rubric_item_id": skill_2w, "score": 3}],
        },
    )
    assert mismatch.status_code == 422


def test_cross_instructor_handover_and_separate_mastery_vs_readiness(client: TestClient):
    inst_a = _auth("inst-a", UserRole.INSTRUCTOR, "Anand Kumar")
    inst_b = _auth("inst-b", UserRole.INSTRUCTOR, "Meera Nair")
    stu1 = _auth("stu-1", UserRole.STUDENT)
    stu2 = _auth("stu-2", UserRole.STUDENT)

    rubrics_4w = client.get("/api/v1/assessments/rubrics?vehicle_category=four_wheeler", headers=inst_a).json()
    clutch_id = next(r["id"] for r in rubrics_4w if r["code"] == "4w_clutch_gears")
    parking_id = next(r["id"] for r in rubrics_4w if r["code"] == "4w_parking_reverse")

    day1 = (datetime.now(UTC) - timedelta(days=2)).isoformat()
    day2 = (datetime.now(UTC) - timedelta(days=1)).isoformat()

    # Instructor A records Lesson 1
    l1 = client.post(
        "/api/v1/assessments/lessons",
        headers=inst_a,
        json={
            "lesson_id": "les-101",
            "lesson_status": "completed",
            "student_id": "stu-1",
            "vehicle_category": "four_wheeler",
            "lesson_date": day1,
            "objectives": "Bite point and bay reversing",
            "weaknesses": ["slope rollback", "mirror checks"],
            "feedback": "Stalled twice on gentle incline; needs slower clutch release.",
            "next_lesson_focus": "Practice slope start and reverse bay markers",
            "test_recommendation": "needs_more_practice",
            "skill_ratings": [
                {"rubric_item_id": clutch_id, "score": 2, "notes": "Abrupt release"},
                {"rubric_item_id": parking_id, "score": 2},
            ],
        },
    )
    assert l1.status_code == 201

    # Duplicate assessment for same completed lesson rejected with 409
    assert (
        client.post(
            "/api/v1/assessments/lessons",
            headers=inst_b,
            json={
                "lesson_id": "les-101",
                "lesson_status": "completed",
                "student_id": "stu-1",
                "vehicle_category": "four_wheeler",
                "objectives": "Duplicate",
                "feedback": "Should fail",
                "skill_ratings": [{"rubric_item_id": clutch_id, "score": 3}],
            },
        ).status_code
        == 409
    )

    # Instructor B reviews Instructor A's handover history before Lesson 2
    history = client.get("/api/v1/assessments/students/stu-1/lessons", headers=inst_b)
    assert history.status_code == 200
    assert history.json()["total"] == 1
    assert history.json()["items"][0]["instructor_name"] == "Anand Kumar"
    assert "slope rollback" in history.json()["items"][0]["weaknesses"]

    # Instructor B records Lesson 2 with 5/5 scores (100% mastery!)
    l2 = client.post(
        "/api/v1/assessments/lessons",
        headers=inst_b,
        json={
            "lesson_id": "les-102",
            "lesson_status": "completed",
            "student_id": "stu-1",
            "vehicle_category": "four_wheeler",
            "lesson_date": day2,
            "objectives": "Full mock test route and parallel parking",
            "weaknesses": ["mirror checks"],
            "feedback": "Huge improvement on clutch and parking; minor mirror reminder.",
            "next_lesson_focus": "Final pre-test confidence run",
            "test_recommendation": "recommended_for_test",
            "skill_ratings": [
                {"rubric_item_id": clutch_id, "score": 5},
                {"rubric_item_id": parking_id, "score": 5},
            ],
        },
    )
    assert l2.status_code == 201
    l2_id = l2.json()["id"]

    # Mastery reflects 100% across rated skills, improving trend, and recurring weaknesses
    mastery = client.get(
        "/api/v1/assessments/students/stu-1/mastery?vehicle_category=four_wheeler",
        headers=stu1,
    )
    assert mastery.status_code == 200
    mdata = mastery.json()
    assert mdata["assessed_lessons_count"] == 2
    assert mdata["overall_mastery_pct"] == 100.0
    clutch_skill = next(s for s in mdata["skills"] if s["rubric_code"] == "4w_clutch_gears")
    assert clutch_skill["trend"] == "improving"
    assert mdata["recurring_weaknesses"][0] == {"weakness": "mirror checks", "occurrences": 2}

    # IMPORTANT: Readiness is SEPARATE from mastery -> still NOT ready until explicitly approved!
    readiness_before = client.get(
        "/api/v1/assessments/students/stu-1/readiness?vehicle_category=four_wheeler",
        headers=inst_b,
    ).json()
    assert readiness_before["overall_mastery_pct"] == 100.0
    assert readiness_before["readiness_status"] == "not_ready"
    assert readiness_before["is_recommended_for_driving_test"] is False
    assert readiness_before["latest_lesson_recommendation"] == "recommended_for_test"

    # Instructor B explicitly approves readiness for driving test
    approve = client.post(
        "/api/v1/assessments/students/stu-1/readiness",
        headers=inst_b,
        json={
            "vehicle_category": "four_wheeler",
            "status": "ready_for_test",
            "rationale": "Consistent lane control, smooth hill starts and clean parallel park.",
            "source_assessment_id": l2_id,
        },
    )
    assert approve.status_code == 201
    assert approve.json()["mastery_snapshot_pct"] == 100.0

    readiness_after = client.get(
        "/api/v1/assessments/students/stu-1/readiness?vehicle_category=four_wheeler",
        headers=stu1,
    ).json()
    assert readiness_after["readiness_status"] == "ready_for_test"
    assert readiness_after["is_recommended_for_driving_test"] is True
    assert len(readiness_after["history"]) == 1

    # Another student cannot view stu-1's mastery or readiness
    assert client.get("/api/v1/assessments/students/stu-1/mastery", headers=stu2).status_code == 403
    assert client.get("/api/v1/assessments/students/stu-1/readiness", headers=stu2).status_code == 403


def test_readiness_requires_evidence_in_the_same_category(client):
    response = client.post("/api/v1/assessments/students/stu-1/readiness",
                           headers=_auth("inst-1", UserRole.INSTRUCTOR),
                           json={"vehicle_category": "two_wheeler", "status": "ready_for_test",
                                 "rationale": "Request without evidence."})
    assert response.status_code == 409
