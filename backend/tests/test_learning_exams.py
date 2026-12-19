"""Test Issue #22: question bank, timed exams/mock tests, server grading, explanations and weak topics."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.modules.learning.models  # noqa: F401
from app.api.learning import UserRole
from learning_auth import create_access_token, learning_session
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.modules.learning.models import LearningExamAttempt


@pytest.fixture()
def db_session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        yield TestingSession
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def client(learning_session, db_session_factory):
    def override_get_db():
        with db_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)


def _auth(user_id: str, role: UserRole) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id=user_id, role=role)}"}


def _seed_questions(client: TestClient, headers: dict[str, str]) -> list[dict]:
    samples = [
        {
            "question_type": "road_sign",
            "prompt": "What does an octagonal red sign with white lettering indicate?",
            "options": ["Give way", "Complete stop before the stop line", "No parking", "School ahead"],
            "correct_option_index": 1,
            "explanation": "The octagonal STOP sign is mandatory and requires a complete halt.",
            "topic": "road_signs",
            "road_sign_code": "M-01",
            "difficulty": "easy",
        },
        {
            "question_type": "road_sign",
            "prompt": "What does an inverted red-bordered triangle sign mean?",
            "options": ["Give way to traffic on the main road", "One-way traffic", "Hospital ahead", "Speed breaker"],
            "correct_option_index": 0,
            "explanation": "An inverted triangle indicates Give Way to cross or merging traffic.",
            "topic": "road_signs",
            "road_sign_code": "M-02",
            "difficulty": "easy",
        },
        {
            "question_type": "mcq",
            "prompt": "When approaching an unmarked intersection, who has right of way?",
            "options": [
                "Vehicle from the left",
                "Vehicle from the right",
                "Faster vehicle",
                "Heavier vehicle",
            ],
            "correct_option_index": 1,
            "explanation": "In India, traffic approaching from your right has right of way at uncontrolled junctions.",
            "topic": "right_of_way",
            "difficulty": "medium",
        },
        {
            "question_type": "mcq",
            "prompt": "What should you do when an emergency ambulance with siren approaches from behind?",
            "options": [
                "Accelerate to stay ahead",
                "Stop immediately in the middle of the lane",
                "Pull safely to the left and allow free passage",
                "Flash headlights",
            ],
            "correct_option_index": 2,
            "explanation": "Always yield to emergency vehicles by moving safely to the left.",
            "topic": "right_of_way",
            "difficulty": "easy",
        },
    ]
    created = []
    for item in samples:
        resp = client.post("/api/v1/learning/questions", headers=headers, json=item)
        assert resp.status_code == 201
        created.append(resp.json())
    return created


def test_question_bank_protected_and_answers_hidden_before_submit(client: TestClient):
    instructor = _auth("inst-1", UserRole.INSTRUCTOR)
    student = _auth("stu-1", UserRole.STUDENT)

    questions = _seed_questions(client, instructor)
    # Students cannot browse raw question bank with answer keys
    assert client.get("/api/v1/learning/questions", headers=student).status_code == 403
    assert client.get("/api/v1/learning/questions", headers=instructor).status_code == 200

    exam_resp = client.post(
        "/api/v1/learning/exams",
        headers=instructor,
        json={
            "title": "LL Mock Test #1",
            "exam_type": "ll_mock_test",
            "vehicle_category": "both",
            "time_limit_minutes": 15,
            "pass_score_pct": 75,
            "question_ids": [q["id"] for q in questions],
        },
    )
    assert exam_resp.status_code == 201
    exam = exam_resp.json()
    assert exam["question_count"] == 4

    # Start attempt -> answer keys and explanations MUST NOT be present
    start = client.post(f"/api/v1/learning/exams/{exam['id']}/attempts", headers=student)
    assert start.status_code == 201
    start_data = start.json()
    assert start_data["status"] == "in_progress"
    for prompt in start_data["questions"]:
        assert "correct_option_index" not in prompt
        assert "explanation" not in prompt

    # Fetching in-progress attempt still hides answers
    mid = client.get(f"/api/v1/learning/attempts/{start_data['attempt_id']}", headers=student)
    assert mid.status_code == 200
    assert "review" not in mid.json()

    # Submit: get both road_signs right (2/2 = 100%) and both right_of_way wrong (0/2 = 0%) => 50% fail
    submit = client.post(
        f"/api/v1/learning/attempts/{start_data['attempt_id']}/submit",
        headers=student,
        json={
            "answers": [
                {"question_id": questions[0]["id"], "selected_option_index": 1},
                {"question_id": questions[1]["id"], "selected_option_index": 0},
                {"question_id": questions[2]["id"], "selected_option_index": 0},
                {"question_id": questions[3]["id"], "selected_option_index": 0},
            ]
        },
    )
    assert submit.status_code == 200
    result = submit.json()
    assert result["status"] == "submitted"
    assert result["correct_count"] == 2
    assert result["score_pct"] == 50.0
    assert result["passed"] is False
    assert len(result["review"]) == 4
    assert result["review"][0]["explanation"] == questions[0]["explanation"]
    assert result["review"][2]["is_correct"] is False
    assert result["review"][2]["correct_option_index"] == 1

    # Duplicate submit blocked with 409
    assert (
        client.post(
            f"/api/v1/learning/attempts/{start_data['attempt_id']}/submit",
            headers=student,
            json={"answers": []},
        ).status_code
        == 409
    )

    # Theory progress exposes weak topic `right_of_way` and ll_theory_ready=False
    prog = client.get("/api/v1/learning/students/stu-1/theory-progress", headers=student)
    assert prog.status_code == 200
    pdata = prog.json()
    assert pdata["graded_attempts"] == 1
    assert pdata["mock_test_passed"] is False
    assert pdata["ll_theory_ready"] is False
    weak_names = [t["topic"] for t in pdata["weak_topics"]]
    assert weak_names == ["right_of_way"]

    # Another student cannot inspect stu-1's theory progress or attempt
    other_student = _auth("stu-2", UserRole.STUDENT)
    assert client.get("/api/v1/learning/students/stu-1/theory-progress", headers=other_student).status_code == 403
    assert client.get(f"/api/v1/learning/attempts/{start_data['attempt_id']}", headers=other_student).status_code == 403


def test_repeat_attempt_passes_mock_test_and_timed_out_status_recorded(
    client: TestClient, db_session_factory
):
    manager = _auth("mgr-1", UserRole.MANAGER)
    student = _auth("stu-1", UserRole.STUDENT)
    questions = _seed_questions(client, manager)

    mock_exam = client.post(
        "/api/v1/learning/exams",
        headers=manager,
        json={
            "title": "LL Mock Test Standard",
            "exam_type": "ll_mock_test",
            "time_limit_minutes": 10,
            "pass_score_pct": 75,
            "question_ids": [q["id"] for q in questions],
        },
    ).json()

    # Attempt 1: Pass with 100%
    a1 = client.post(f"/api/v1/learning/exams/{mock_exam['id']}/attempts", headers=student).json()
    res1 = client.post(
        f"/api/v1/learning/attempts/{a1['attempt_id']}/submit",
        headers=student,
        json={
            "answers": [
                {"question_id": q["id"], "selected_option_index": q["correct_option_index"]}
                for q in questions
            ]
        },
    ).json()
    assert res1["score_pct"] == 100.0
    assert res1["passed"] is True

    # Attempt 2: Simulate timer expiry before submission -> status recorded as timed_out
    a2 = client.post(f"/api/v1/learning/exams/{mock_exam['id']}/attempts", headers=student).json()
    with db_session_factory() as session:
        session.execute(
            update(LearningExamAttempt)
            .where(LearningExamAttempt.id == a2["attempt_id"])
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=5))
        )
        session.commit()

    res2 = client.post(
        f"/api/v1/learning/attempts/{a2['attempt_id']}/submit",
        headers=student,
        json={
            "answers": [
                {"question_id": questions[0]["id"], "selected_option_index": 1},
            ]
        },
    )
    assert res2.status_code == 200
    assert res2.json()["status"] == "timed_out"
    assert res2.json()["correct_count"] == 1
    assert res2.json()["score_pct"] == 25.0

    # History retains both attempts and staff can read theory progress
    history = client.get("/api/v1/learning/students/stu-1/attempts", headers=manager)
    assert history.status_code == 200
    assert history.json()["total"] == 2

    progress = client.get("/api/v1/learning/students/stu-1/theory-progress", headers=manager).json()
    assert progress["mock_tests_completed"] == 2
    assert progress["mock_test_passed"] is True
    assert progress["best_mock_test_score_pct"] == 100.0
    assert progress["ll_theory_ready"] is True
