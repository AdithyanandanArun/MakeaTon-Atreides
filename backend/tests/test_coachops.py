from learning_auth import learning_session  # noqa: F401
from test_practical_assessments import client, _auth  # noqa: F401
from app.api.learning import UserRole


def test_suggested_objective_override_and_progress(client):
    coach = _auth("inst-a", UserRole.INSTRUCTOR)
    student = _auth("stu-1", UserRole.STUDENT)
    rubrics = client.get("/api/v1/assessments/rubrics?vehicle_category=four_wheeler", headers=coach).json()
    payload = {"lesson_id": "lesson-a", "student_id": "stu-1", "vehicle_category": "four_wheeler",
               "objectives": "Practise braking", "feedback": "Keep practising", "skill_ratings": [
                   {"rubric_item_id": rubrics[0]["id"], "score": 1}]}
    assert client.post("/api/v1/assessments/lessons", headers=coach, json=payload).status_code == 201
    response = client.get("/api/v1/assessments/students/stu-1/coaching-progress", headers=student)
    assert response.status_code == 200
    progress = response.json()
    assert rubrics[0]["name"] in progress["objective"]
    assert progress["timeline"][0]["average_score"] == 1
    payload.update(lesson_id="lesson-b", suggested_objective=progress["objective"], objectives="Practise turns")
    assert client.post("/api/v1/assessments/lessons", headers=coach, json=payload).status_code == 422
    payload["override_reason"] = "Road conditions require turns"
    saved = client.post("/api/v1/assessments/lessons", headers=coach, json=payload)
    assert saved.status_code == 201
    assert saved.json()["override_reason"] == payload["override_reason"]
    assert client.get("/api/v1/assessments/students/other/coaching-progress", headers=student).status_code == 403


def test_booking_recommendation_is_authoritative_and_uses_latest_theory(client):
    from datetime import UTC, datetime, timedelta
    from app.db.session import get_db
    from app.main import app
    from app.modules.courses.models import CourseEnrolment
    from app.modules.learning.models import LearningExam, LearningExamAttempt
    from app.modules.scheduling.models import Booking

    now = datetime.now(UTC)
    sessions = app.dependency_overrides[get_db]()
    db = next(sessions)
    try:
        db.add(CourseEnrolment(student_id=12, course_id=1, course_version_id=1,
            vehicle_categories=["four_wheeler"], purchased_price=100, status="active",
            purchased_terms={"course_name": "Driving", "curriculum_items": [
                {"skill": "Controls", "objective": "Practise controls"},
                {"skill": "Turns", "objective": "Practise turns"}]},
            credits_total={}, credits_remaining={}))
        db.add_all([Booking(id=i, student_id=12, instructor_id=3, vehicle_id=1,
            category="four_wheeler", start_at=now + timedelta(hours=i),
            end_at=now + timedelta(hours=i, minutes=30), status="completed", kind="practical") for i in (1, 2)])
        db.add(LearningExam(id="exam", title="Theory", exam_type="practice_exam", vehicle_category="both", created_by="3"))
        db.add(LearningExamAttempt(id="attempt", exam_id="exam", student_id="12", status="submitted",
            expires_at=now, submitted_at=now, total_questions=10, correct_count=4, score_pct=40, passed=False))
        db.commit()
    finally:
        sessions.close()
    coach = _auth("3", UserRole.INSTRUCTOR)
    rubrics = client.get("/api/v1/assessments/rubrics?vehicle_category=four_wheeler", headers=coach).json()
    progress_url = "/api/v1/assessments/students/12/coaching-progress"
    suggestion = client.get(progress_url, headers=coach).json()
    assert suggestion["latest_theory"]["score_pct"] == 40
    assert "theory" in suggestion["objective"].lower()
    payload = {"lesson_id": "1", "student_id": "12", "vehicle_category": "four_wheeler",
               "objectives": "Practise controls", "feedback": "Good progress",
               "skill_ratings": [{"rubric_item_id": rubrics[0]["id"], "score": 4}]}
    # An omitted suggestion cannot avoid the reason requirement.
    assert client.post("/api/v1/assessments/lessons", headers=coach, json=payload).status_code == 422
    payload.update(suggested_objective="Old suggestion", override_reason="Focus on controls")
    assert client.post("/api/v1/assessments/lessons", headers=coach, json=payload).status_code == 409
    payload["suggested_objective"] = suggestion["objective"]
    saved = client.post("/api/v1/assessments/lessons", headers=coach, json=payload)
    assert saved.status_code == 201, saved.text
    assert saved.json()["suggested_objective"] == suggestion["objective"]
    updated = client.get(progress_url, headers=coach).json()
    assert "Practise turns" in updated["objective"]
    assert "Practise controls" not in updated["objective"]
