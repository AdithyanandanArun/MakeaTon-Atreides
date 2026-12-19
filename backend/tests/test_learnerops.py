"""Isolated SQLite coverage for post-test licensing follow-up."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.modules.courses.models import Course
from app.modules.fleet import models as fleet_models  # Register referenced tables for SQLite.
from app.modules.identity.models import Account, OperationsAccount, Role
from app.modules.licensing import service
from app.modules.licensing.models import Application, LicenceReview, TestAttempt as LicenceTestAttempt
from app.modules.licensing.schemas import LicenceReviewInput
from app.modules.routes import models as route_models  # Register booking foreign keys.
from app.modules.students.models import Registration, Student


@pytest.fixture
def school():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        actor = Account(
            id=uuid4(), email="learner@example.test", display_name="Learner",
            operations_id=1, password_hash="unused", role=Role.STUDENT,
        )
        staff = Account(
            id=uuid4(), email="staff@example.test", display_name="Staff",
            operations_id=2, password_hash="unused", role=Role.ADMINISTRATOR,
        )
        student = Student(id=1, account_id=actor.id, phone="9000000000")
        two_wheeler = Registration(student_id=1, category="two_wheeler", status="approved")
        four_wheeler = Registration(student_id=1, category="four_wheeler", status="approved")
        db.add_all([
            actor, staff, student,
            OperationsAccount(id=1, role="student", name="Learner"),
            OperationsAccount(id=2, role="manager", name="Office"),
            two_wheeler, four_wheeler,
        ])
        db.commit()
        yield db, actor, staff, student, two_wheeler, four_wheeler
    engine.dispose()


def passing_application(db, *, kind="driving", category="four_wheeler", status="passed"):
    application = Application(student_id=1, category=category, kind=kind, status=status)
    db.add(application)
    db.flush()
    db.add(LicenceTestAttempt(
        application_id=application.id, number=1, starts_at=datetime.now(UTC) - timedelta(days=1),
        location="Test centre", outcome="passed",
    ))
    db.commit()
    return application


def test_review_is_private_idempotent_and_only_after_pass(school):
    db, actor, _staff, _student, _two_wheeler, _four_wheeler = school
    application = Application(student_id=1, category="four_wheeler", kind="driving", status="failed")
    db.add(application)
    db.flush()
    db.add(LicenceTestAttempt(
        application_id=application.id, number=1, starts_at=datetime.now(UTC) - timedelta(days=1),
        location="Test centre", outcome="failed", failure_reason="Missed a mirror check",
    ))
    db.commit()
    feedback = LicenceReviewInput(rating=5, feedback="Patient and clear instruction.")

    with pytest.raises(HTTPException, match="passed test"):
        service.submit_review(db, application, feedback, actor)

    application.status = "passed"
    db.get(LicenceTestAttempt, 1).outcome = "passed"
    db.commit()
    saved = service.submit_review(db, application, feedback, actor)
    assert saved.application_id == application.id
    assert service.submit_review(db, application, feedback, actor).application_id == application.id
    assert db.get(LicenceReview, application.id).feedback == "Patient and clear instruction."
    with pytest.raises(HTTPException, match="already been submitted"):
        service.submit_review(db, application, feedback.model_copy(update={"rating": 4}), actor)
    assert service.read_application(db, application).review.rating == 5


def test_passed_learner_test_offers_approved_category_course(school):
    db, _actor, _staff, _student, _two_wheeler, registration = school
    course = Course(
        name="Car learner to road course", category="four_wheeler", price=Decimal("7500.00"),
        duration_days=30, lesson_count=12, curriculum="Practical driving", requirements="",
        additional=False, active=True,
    )
    db.add(course)
    db.flush()
    registration.course_id = course.id
    db.commit()
    application = passing_application(db, kind="learner", category="four_wheeler")

    result = service.read_application(db, application)

    assert result.next_course_offer.course_id == course.id
    assert result.next_course_offer.category == "four_wheeler"
    assert "valid learner licence" in result.next_course_offer.reason


def test_failed_test_has_focused_practice_and_retest_prompts(school):
    db, _actor, _staff, _student, _two_wheeler, _four_wheeler = school
    application = Application(student_id=1, category="four_wheeler", kind="driving", status="failed")
    db.add(application)
    db.flush()
    db.add(LicenceTestAttempt(
        application_id=application.id, number=2, starts_at=datetime.now(UTC) - timedelta(days=1),
        location="Test centre", outcome="failed", failure_reason="Stalled on the hill start",
    ))
    db.commit()

    result = service.read_application(db, application)

    assert "driving practice" in result.practice_prompt
    assert "Stalled on the hill start" in result.practice_prompt
    assert "retest appointment" in result.retest_prompt
    assert "reservation checks" in result.retest_prompt


def test_review_endpoint_restricts_read_and_submission(school):
    from fastapi.testclient import TestClient
    from app.api.dependencies import current_user
    from app.db.session import get_db
    from app.main import app

    db, actor, staff, _student, _two_wheeler, _four_wheeler = school
    application = passing_application(db)
    outsider = Account(id=uuid4(), email="other@example.test", display_name="Other", operations_id=3,
                       password_hash="unused", role=Role.STUDENT)
    db.add_all([OperationsAccount(id=3, role="student", name="Other"), outsider])
    db.commit()
    current = [actor]
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[current_user] = lambda: current[0]
    path = f"/api/v1/students/1/licensing/{application.id}/review"
    try:
        with TestClient(app) as client:
            current[0] = outsider
            assert client.post(path, json={"rating": 4}).status_code == 404
            assert client.get("/api/v1/students/1/licensing").status_code == 404
            current[0] = staff
            assert client.post(path, json={"rating": 4}).status_code == 403
            current[0] = actor
            response = client.post(path, json={"rating": 4, "feedback": "Helpful instructor"})
            assert response.status_code == 200, response.text
            assert response.json()["review"]["feedback"] == "Helpful instructor"
            current[0] = outsider
            assert client.get("/api/v1/students/1/licensing").status_code == 404
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(current_user, None)
