"""Test Issue #22: question bank, timed exams/mock tests, server grading, explanations and weak topics."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from learning_auth import create_access_token, learning_session  # noqa: F401
from sqlalchemy import create_engine, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.modules.learning.models  # noqa: F401
from app.api.learning import UserRole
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
def client(learning_session, db_session_factory):  # noqa: F811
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


def test_shuffled_paper_uses_original_version_after_edits(client):
    manager = _auth("mgr-1", UserRole.MANAGER)
    student = _auth("stu-1", UserRole.STUDENT)
    questions = _seed_questions(client, manager)
    exam = client.post("/api/v1/learning/exams", headers=manager, json={
        "title": "Signs and priority", "exam_type": "practice_exam",
        "question_ids": [q["id"] for q in questions],
    }).json()
    url = f"/api/v1/learning/exams/{exam['id']}/attempts?shuffle=true&topic=road_signs"
    paper = client.post(url, headers=student).json()
    assert len(paper["questions"]) == 2
    assert all("correct_option_index" not in q and "explanation" not in q for q in paper["questions"])
    attempt = f"/api/v1/learning/attempts/{paper['attempt_id']}"
    q0 = questions[0]
    assert client.patch(f"/api/v1/learning/questions/{q0['id']}", headers=manager, json={
        "prompt": "Changed after enrolment", "options": ["Now", "Then"],
        "correct_option_index": 0, "explanation": "Revised", "is_active": False,
    }).status_code == 200
    assert client.get(attempt, headers=student).json()["questions"] == paper["questions"]
    keys = {q["id"]: q["options"][q["correct_option_index"]] for q in questions}
    answers = [{"question_id": q["question_id"], "selected_option_index": q["options"].index(keys[q["question_id"]])}
               for q in paper["questions"]]
    result = client.post(attempt + "/submit", headers=student, json={"answers": answers}).json()
    assert result["passed"] and result["score_pct"] == 100
    review = client.get(attempt, headers=student).json()["review"]
    reviewed = next(q for q in review if q["question_id"] == q0["id"])
    assert reviewed["prompt"] == q0["prompt"] and reviewed["explanation"] == q0["explanation"]
    assert client.post(url, headers=student).json()["total_questions"] == 1


def test_assigned_exam_requires_passing_grade_and_batch_is_atomic(client, db_session_factory):
    from app.modules.scheduling.models import Booking
    from app.modules.students.models import Student

    manager = _auth("mgr-1", UserRole.MANAGER)
    learner = _auth("1", UserRole.STUDENT)
    questions = _seed_questions(client, manager)
    exam = client.post("/api/v1/learning/exams", headers=manager, json={
        "title": "Assigned road signs", "exam_type": "practice_exam",
        "question_ids": [q["id"] for q in questions],
    }).json()
    url = f"/api/v1/learning/exams/{exam['id']}"
    with db_session_factory.begin() as db:
        now = datetime.now(UTC)
        db.add_all([Student(id=1, phone="1234567890"), Student(id=2, phone="1234567891"),
                    Booking(id=5, student_id=1, vehicle_id=2, instructor_id=3, category="four_wheeler",
                            start_at=now, end_at=now + timedelta(hours=1), kind="trial")])
    assignment = url + "/assignments"
    assert client.post(assignment, headers=learner, json={"student_ids": [1]}).status_code == 403
    assert client.post(assignment, headers=manager, json={"student_ids": [1, 999]}).status_code == 404
    response = client.post(assignment, headers=manager, json={"student_ids": [2, 1], "booking_ids": [5]})
    assert response.status_code == 201, response.text
    assert len(response.json()) == 2 and response.json()[0]["booking_ids"] == [5]
    path = "/api/v1/learning/students/1"
    item = client.get(path + "/resources", headers=learner).json()["items"][0]
    assert item["resource"]["exam_id"] == exam["id"]
    assert client.put(path + "/completions/" + item["resource"]["id"],
                      headers=learner, json={"status": "completed"}).status_code == 409
    paper = client.post(url + "/attempts", headers=learner).json()
    answers = [{"question_id": q["id"], "selected_option_index": q["correct_option_index"]} for q in questions]
    grade = client.post(f"/api/v1/learning/attempts/{paper['attempt_id']}/submit",
                        json={"answers": answers}, headers=learner)
    assert grade.json()["passed"]
    assert client.get(path + "/summary", headers=learner).json()["completed_count"] == 1
    assert client.get("/api/v1/learning/students/2/summary", headers=manager).json()["completed_count"] == 0
