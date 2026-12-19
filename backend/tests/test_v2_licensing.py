"""Exercise the V2 licence lifecycle without touching a shared database."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.modules.documents.models import Document
from app.modules.fleet import models as fleet_models  # Register referenced tables for SQLite.
from app.modules.routes import models as route_models  # Register booking foreign keys.
from app.modules.identity.models import Account, OperationsAccount, Role
from app.modules.instructors.service import SCHOOL
from app.modules.licensing import service
from app.modules.licensing.models import Application, IssuedLicence
from app.modules.licensing.router import calendar
from app.modules.licensing.schemas import (
    Appointment,
    CancelAppointment,
    ExistingLicence,
)
from app.modules.notifications.models import Notification
from app.modules.students.models import Registration, Student


@pytest.fixture
def school():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        actor = Account(id=uuid4(), email="admin@example.test", display_name="Admin",
                        operations_id=2, password_hash="unused", role=Role.ADMINISTRATOR)
        student = Student(id=1, phone="9000000000")
        db.add_all([actor, student, OperationsAccount(id=1, role="student", name="Learner"),
                    OperationsAccount(id=2, role="manager", name="Office"),
                    Registration(student_id=1, category="four_wheeler", status="approved"),
                    Registration(student_id=1, category="two_wheeler", status="approved")])
        db.commit()
        yield db, actor, student
    engine.dispose()


def licence(db, actor, kind="learner", category="four_wheeler"):
    previous = db.scalars(select(Document).where(Document.student_id == 1, Document.kind == f"{kind}_licence").order_by(Document.created_at.desc())).first()
    created = (previous.created_at + timedelta(seconds=1)) if previous else datetime.now(UTC)
    doc = Document(student_id=1, uploader_id=actor.id, kind=f"{kind}_licence", status="verified", created_at=created,
                   filename="proof.pdf", media_type="application/pdf", content=b"%PDF-1.4")
    db.add(doc)
    db.commit()
    today = datetime.now(SCHOOL).date()
    return ExistingLicence(number="REG-1", kind=kind, category=category, document_id=doc.id,
                           valid_from=today - timedelta(days=30), valid_until=today + timedelta(days=7))


def test_existing_licence_eligibility_wait_reminders_and_renewal(school):
    db, actor, student = school
    data = licence(db, actor)
    first = service.record_existing(db, student, data, actor)
    assert service.record_existing(db, student, data, actor).id == first.id
    assert service.practical_eligibility(db, 1, data.category).eligible
    assert not service.practical_eligibility(db, 1, "two_wheeler").eligible
    assert not service.practical_eligibility(db, 1, data.category, on=data.valid_until + timedelta(days=1)).eligible
    with pytest.raises(HTTPException, match="Schedule"):
        service.require_test_window(db, 1, data.category, data.valid_from + timedelta(days=29))
    today = data.valid_from + timedelta(days=30)
    service.require_test_window(db, 1, data.category, today)
    assert service.stage_expiry_reminders(db, today) == 2
    assert service.stage_expiry_reminders(db, today) == 0
    assert sorted(db.scalars(select(Notification.recipient_user_id))) == ["1", "2"]
    db.get(IssuedLicence, first.id).valid_until = today - timedelta(days=1)
    db.commit()
    renewed = service.record_existing(db, student, licence(db, actor), actor)
    assert first.status == "expired" and renewed.id != first.id
    assert service.learner_expiry(date(2023, 8, 31)) == date(2024, 2, 29)


def test_verified_refresher_cannot_use_driving_licence_as_learner_proof(school):
    db, actor, student = school
    data = licence(db, actor, "driving")
    service.record_existing(db, student, data, actor)
    assert service.practical_eligibility(db, 1, data.category).eligible
    with pytest.raises(HTTPException, match="learner licence"):
        service.require_test_window(db, 1, data.category, data.valid_until)
    with pytest.raises(HTTPException, match="verified licence document"):
        service.record_existing(db, student, data.model_copy(update={"kind": "learner"}), actor)
    with pytest.raises(HTTPException, match="validity"):
        service.validate_validity("learner", data.model_copy(update={
            "valid_until": service.learner_expiry(data.valid_from) + timedelta(days=1)}))


def test_cancel_and_rebook_preserves_calendar_history(school):
    db, actor, student = school
    application = Application(student_id=student.id, category="four_wheeler", kind="learner", status="submitted")
    db.add(application)
    db.commit()
    when = datetime.now(UTC) + timedelta(days=5)
    service.schedule(db, application, Appointment(starts_at=when, location="Centre"), actor)
    payload = CancelAppointment(attempt_number=1, reason="Office closed")
    service.cancel(db, application, payload, actor)
    service.cancel(db, application, payload, actor)
    service.schedule(db, application, Appointment(starts_at=when - timedelta(days=1), location="Annex"), actor)
    history = service.read_application(db, application)
    assert [r.outcome for r in history.attempts] == ["cancelled", None]
    rows = calendar(when.date() - timedelta(days=2), when.date() + timedelta(days=1),
                    db, actor, offset=0, limit=10)
    assert [row.location for row in rows] == ["Annex", "Centre"]


def test_test_booking_checks_window_even_before_rto_calendar_entry(school):
    from app.modules.scheduling.service import _validate_student

    db, actor, student = school
    data = licence(db, actor)
    service.record_existing(db, student, data, actor)
    first = datetime.combine(data.valid_from + timedelta(days=30), datetime.min.time(), tzinfo=SCHOOL)
    with pytest.raises(HTTPException, match="Schedule"):
        _validate_student(db, 1, "test", "four_wheeler", first - timedelta(minutes=1))
    assert _validate_student(db, 1, "test", "four_wheeler", first).id == 1


def test_practical_requirement_uses_enrolled_category_and_purchase_snapshot(school):
    from app.modules.courses.models import Course, CourseEnrolment

    db, actor, student = school
    course = Course(name="Full course", category="combined", price=9000, duration_days=70,
                    lesson_count=99, curriculum="Basic driving", requirements="", active=True, additional=False)
    db.add(course)
    db.flush()
    registration = service.require_registration(db, student.id, "four_wheeler")
    registration.course_id = course.id
    db.add(CourseEnrolment(student_id=student.id, course_id=course.id, course_version_id=1,
                           vehicle_categories=["four_wheeler"], purchased_price=5000, purchased_terms={},
                           credits_total={"four_wheeler:practical": 6}, credits_remaining={}, status="active"))
    db.commit()
    assert service.practical_requirement(db, registration) == 6


def test_revoked_or_replaced_licence_releases_application(school):
    db, actor, student = school
    data = licence(db, actor)
    first = service.record_existing(db, student, data, actor)
    doc = db.get(Document, data.document_id)
    doc.status = "rejected"
    db.commit()
    assert not service.practical_eligibility(db, student.id, data.category).eligible
    assert service.read_application(db, first).status == "expired"
    replacement = licence(db, actor)
    db.get(Document, replacement.document_id).created_at = datetime.now(UTC) + timedelta(seconds=1)
    db.commit()
    second = service.record_existing(db, student, replacement, actor)
    assert first.status == "expired" and second.id != first.id


def test_existing_rejects_superseded_proof_and_preview_checks_category(school):
    from fastapi import Response
    from app.modules.licensing.router import paperwork_preview

    db, actor, student = school
    data = licence(db, actor)
    old = db.get(Document, data.document_id)
    newer = Document(student_id=student.id, uploader_id=actor.id, kind=old.kind, status="pending",
                     filename="new.pdf", media_type="application/pdf", content=b"new",
                     created_at=datetime.now(UTC) + timedelta(seconds=1))
    db.add(newer)
    db.commit()
    with pytest.raises(HTTPException, match="verified licence document"):
        service.record_existing(db, student, data, actor)
    newer.status = "verified"
    db.commit()
    data = data.model_copy(update={"document_id": newer.id})
    service.record_existing(db, student, data, actor)
    assert "learner_licence" not in paperwork_preview(student.id, "driving", db, actor, Response(),
                                                       "four_wheeler").missing_documents
    assert "learner_licence" in paperwork_preview(student.id, "driving", db, actor, Response(),
                                                   "two_wheeler").missing_documents
    newer.expires_on = datetime.now(SCHOOL).date() - timedelta(days=1)
    db.commit()
    assert "learner_licence" in paperwork_preview(student.id, "driving", db, actor, Response(),
                                                   "four_wheeler").missing_documents
