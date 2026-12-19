"""Phase 1 SPEC §§12–15 and §22 probes using isolated SQLite fixtures."""
# ruff: noqa: F811  # Pytest injects the imported fixtures by name.
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from learning_auth import create_access_token, learning_session  # noqa: F401
from sqlalchemy import select
from test_learning_exams import _auth, _seed_questions, client, db_session_factory  # noqa: F401
from test_v2_licensing import licence, school  # noqa: F401

from app.api.learning import UserRole
from app.modules.licensing import service
from app.modules.licensing.models import Application
from app.modules.licensing.schemas import Appointment, Result, VerifyLicence
from app.modules.notifications.models import Notification
from app.modules.notifications.worker import reminders
from app.modules.scheduling.models import Booking
from app.modules.students.models import Registration, Student

LEARNING = "/api/v1/learning"
SKILLS = "/api/v1/assessments"


def test_numeric_booking_handover_and_author_identity(client, db_session_factory):
    def instructor(user_id, assigned):
        token = create_access_token(user_id=user_id, role=UserRole.INSTRUCTOR,
                                    assigned_students=frozenset(assigned))
        return {"Authorization": f"Bearer {token}"}

    original, replacement = instructor("18", ["37"]), instructor("19", ["37"])
    now = datetime.now(UTC)
    with db_session_factory.begin() as db:
        db.add(Booking(id=81, student_id=37, instructor_id=18, vehicle_id=4,
                       category="two_wheeler", kind="practical", status="completed",
                       start_at=now - timedelta(hours=2), end_at=now - timedelta(hours=1)))
    rubric = client.get(f"{SKILLS}/rubrics?vehicle_category=two_wheeler", headers=original).json()[0]
    payload = {"student_id": "37", "lesson_id": "81", "vehicle_category": "two_wheeler",
               "objectives": "Low speed control", "feedback": "Repeat narrow turns",
               "skill_ratings": [{"rubric_item_id": rubric["id"], "score": 2}]}
    assert client.post(f"{SKILLS}/lessons", json=payload, headers=replacement).status_code == 409
    saved = client.post(f"{SKILLS}/lessons", json=payload, headers=original)
    assert saved.status_code == 201, saved.text
    path = f"{SKILLS}/students/37/lessons"
    assert client.get(path, headers=replacement).json()["items"][0]["feedback"] == payload["feedback"]
    assert client.get(path, headers=instructor("20", [])).status_code == 403
    edit = f"{SKILLS}/lessons/{saved.json()['id']}/feedback"
    assert client.patch(edit, headers=replacement, json={"feedback": "Changed"}).status_code == 403


def test_interrupted_mock_review_matches_saved_history(client):
    manager, learner = _auth("24", UserRole.MANAGER), _auth("39", UserRole.STUDENT)
    questions = _seed_questions(client, manager)
    exam = client.post(f"{LEARNING}/exams", headers=manager, json={
        "title": "Priority and signs", "exam_type": "ll_mock_test",
        "question_ids": [q["id"] for q in questions], "pass_score_pct": 75,
    }).json()
    url = f"{LEARNING}/exams/{exam['id']}/attempts"
    assert client.post(url + "?topic=road_signs", headers=learner).status_code == 422
    paper = client.post(url, headers=learner).json()
    path = f"{LEARNING}/attempts/{paper['attempt_id']}"
    assert client.get(path, headers=_auth("40", UserRole.STUDENT)).status_code == 403
    answers = [{"question_id": q["id"], "selected_option_index": q["correct_option_index"]}
               for q in questions[:3]]
    assert client.post(path + "/submit", headers=learner, json={"answers": answers * 2}).status_code == 422
    assert client.get(path, headers=learner).json() == paper
    grade = client.post(path + "/submit", headers=learner, json={"answers": answers}).json()
    assert grade["passed"] and grade["score_pct"] == 75
    assert client.post(path + "/submit", headers=learner, json={"answers": answers}).status_code == 409
    assert client.get(path, headers=learner).json() == grade


def test_course_assignment_notifies_enrolled_learner(client, db_session_factory):
    manager, learner = _auth("24", UserRole.MANAGER), _auth("39", UserRole.STUDENT)
    with db_session_factory.begin() as db:
        db.add(Student(id=39, phone="9000000039"))
        db.add(Registration(student_id=39, course_id=77, status="approved", category="four_wheeler"))
    enrollment = {"student_id": "39", "course_id": "77", "vehicle_category": "both"}
    assert client.post(f"{LEARNING}/enrolments", headers=manager, json=enrollment).status_code == 201
    dropped = {**enrollment, "student_id": "40", "status": "dropped"}
    assert client.post(f"{LEARNING}/enrolments", headers=manager, json=dropped).status_code == 201
    resource = client.post(f"{LEARNING}/resources", headers=manager, json={
        "title": "Crossing in rain", "resource_type": "traffic_rule",
        "content_body": "Allow extra stopping distance.",
    }).json()
    assignment = {"resource_id": resource["id"], "target_type": "course", "course_id": "77"}
    assert client.post(f"{LEARNING}/assignments", headers=manager, json=assignment).status_code == 201
    items = client.get(f"{LEARNING}/students/39/resources", headers=learner).json()["items"]
    assert [item["resource"]["id"] for item in items] == [resource["id"]]
    with db_session_factory() as db:
        recipients = db.scalars(select(Notification.recipient_user_id).filter_by(event_type="resource_assignment"))
        assert list(recipients) == ["39"]


def test_retest_history_and_issuance_pending(school):
    db, actor, student = school
    application = Application(student_id=student.id, category="two_wheeler", kind="learner", status="submitted")
    db.add(application)
    db.commit()
    first = datetime.now(UTC) - timedelta(days=6)
    service.schedule(db, application, Appointment(starts_at=first, location="North"), actor)
    service.record_result(db, application, Result(attempt_number=1, outcome="failed", failure_reason="Signs"), actor)
    with pytest.raises(HTTPException, match="retest"):
        service.schedule(db, application, Appointment(starts_at=first, location="North"), actor)
    service.schedule(db, application, Appointment(starts_at=first + timedelta(days=5), location="South"), actor)
    service.record_result(db, application, Result(attempt_number=2, outcome="passed"), actor)
    db.expire_all()
    history = service.read_application(db, application)
    assert [(a.outcome, a.failure_reason) for a in history.attempts] == [("failed", "Signs"), ("passed", None)]
    assert history.status == "passed" and history.licence is None and history.pending_requirements
    assert not service.practical_eligibility(db, student.id, application.category).eligible


def test_expiry_reaches_responsible_staff(school):
    db, actor, student = school
    data = licence(db, actor)
    application = service.record_existing(db, student, data, actor)
    assert application.responsible_id == actor.id
    service.stage_expiry_reminders(db, data.valid_until - timedelta(days=14))
    db.commit()
    recipients = set(db.scalars(select(Notification.recipient_user_id)))
    assert {str(student.id), str(actor.operations_id)} <= recipients


def test_learner_issue_cannot_backdate_the_wait_period(school):
    db, actor, student = school
    data = licence(db, actor)
    application = Application(student_id=student.id, category=data.category, kind="learner", status="submitted")
    db.add(application)
    db.commit()
    when = datetime.now(UTC) - timedelta(hours=1)
    service.schedule(db, application, Appointment(starts_at=when, location="Central"), actor)
    service.record_result(db, application, Result(attempt_number=1, outcome="passed"), actor)
    proof = VerifyLicence(**data.model_dump(exclude={"kind", "category"}))
    with pytest.raises(HTTPException, match="passing test date"):
        service.issue(db, application, proof, actor)
    issued_on = when.astimezone(service.SCHOOL).date()
    service.issue(db, application, proof.model_copy(update={"valid_from": issued_on}), actor)
    assert service.read_application(db, application).test_eligible_from == issued_on + timedelta(days=30)


def test_rto_appointment_reaches_responsible_staff(school):
    db, actor, student = school
    application = Application(student_id=student.id, category="two_wheeler", kind="learner",
                              status="submitted", responsible_id=actor.id)
    db.add(application)
    db.commit()
    when = datetime.now(UTC) + timedelta(days=9)
    service.schedule(db, application, Appointment(starts_at=when, location="West"), actor)
    reminders(db, when - timedelta(hours=12))
    db.commit()
    reminders(db, when - timedelta(hours=12))
    db.commit()
    recipients = db.scalars(select(Notification.recipient_user_id).filter_by(
        event_type="test_appointment", title="Upcoming RTO appointment",
    ))
    assert sorted(recipients) == sorted([str(student.id), str(actor.operations_id)])


def test_replaced_identity_proof_no_longer_satisfies_checklist(school):
    from app.modules.documents.models import Document
    from app.modules.documents.service import current_documents, verified_documents

    db, actor, student = school
    now = datetime.now(UTC)
    for age, status in [(2, "verified"), (1, "pending")]:
        db.add(Document(student_id=student.id, uploader_id=actor.id, kind="identity",
                        filename=f"{age}.pdf", content=b"fixture", media_type="application/pdf",
                        created_at=now - timedelta(days=age), status=status))
    db.commit()
    assert current_documents(db, student.id)["identity"].status == "pending"
    assert "identity" not in verified_documents(db, student.id)
