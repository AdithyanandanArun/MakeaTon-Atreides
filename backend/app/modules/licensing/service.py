"""Advance licence applications from verified documents through issuance."""

from datetime import UTC, date, datetime

from fastapi import HTTPException
from sqlalchemy import select
from app.modules.notifications.service import notify_student
from sqlalchemy.orm import Session

from app.integrations import operations
from app.integrations.rto.gateway import RtoGateway
from app.modules.audit.service import record_change
from app.modules.documents import service as documents
from app.modules.documents.models import DocumentKind
from app.modules.identity.models import Account
from app.modules.licensing.models import Application, ApplicationEvidence, IssuedLicence, LicenceKind, TestAttempt
from app.modules.licensing.schemas import ApplicationView, Appointment, AttemptView, Eligibility, PrepareApplication, Result, VerifyLicence
from app.modules.students.models import Registration, Student

NEXT_REQUIREMENTS = {
    "prepared": ["Record external submission"],
    "submitted": ["Record test appointment"],
    "scheduled": ["Record test result"],
    "failed": ["Record retest appointment"],
    "passed": ["Verify and record issued licence"],
    "issued": [],
}


def require_registration(db: Session, student_id: int, category: str) -> Registration:
    registration = db.scalar(select(Registration).filter_by(student_id=student_id, category=category))
    if registration is None or registration.status != "approved":
        raise HTTPException(409, "An approved registration for this category is required.")
    return registration


def evidence_for(db: Session, student_id: int, kind: str):
    verified = documents.verified_documents(db, student_id)
    required = list(documents.APPLICATION_PROOFS)
    if kind == LicenceKind.DRIVING:
        required.append(DocumentKind.LEARNER_LICENCE)
    missing = [item for item in required if item not in verified]
    if missing:
        raise HTTPException(409, "Verify these documents first: " + ", ".join(missing))
    return [verified[item] for item in required]


def prepare(db: Session, student: Student, data: PrepareApplication, actor: Account) -> Application:
    documents.lock_student(db, student.id)
    registration = require_registration(db, student.id, data.category)
    application = db.scalar(select(Application).filter_by(
        student_id=student.id, category=data.category, kind=data.kind,
    ))
    if application is not None:
        return application
    if data.kind == LicenceKind.DRIVING:
        require_driving_readiness(db, registration)
    verified = evidence_for(db, student.id, data.kind)
    application = Application(student_id=student.id, category=data.category, kind=data.kind)
    db.add(application)
    db.flush()
    record_change(db, actor.id, "licence.prepared", "licence_application", application.id)
    db.add_all([ApplicationEvidence(application_id=application.id, document_id=item.id) for item in verified])
    db.commit()
    return application


def require_driving_readiness(db: Session, registration: Registration, *, on: date | None = None) -> None:
    eligibility = practical_eligibility(db, registration.student_id, registration.category, on=on)
    if not eligibility.eligible:
        raise HTTPException(409, eligibility.reason)
    operations.require_available(db, operations.courses.name)
    lessons = db.scalar(select(operations.courses.c.lesson_count).where(
        operations.courses.c.id == registration.course_id,
    ))
    if lessons is None:
        raise HTTPException(409, "Assign a course with a lesson requirement before preparing a driving test.")
    if operations.completed_practical_count(db, registration.student_id, registration.category) < lessons:
        raise HTTPException(409, "Complete the assigned course's practical lessons before the driving test.")
    if not operations.recommended_for_test(db, registration.student_id, registration.category):
        raise HTTPException(409, "An instructor must mark this category ready for the driving test.")


def get_application(db: Session, student_id: int, application_id: int, *, lock: bool = False) -> Application:
    query = select(Application).filter_by(id=application_id, student_id=student_id)
    application = db.scalar(query.with_for_update() if lock else query)
    if application is None:
        raise HTTPException(404, "Licence application not found.")
    return application


def record_submission(db: Session, application: Application, reference: str,
                      gateway: RtoGateway, actor: Account) -> None:
    if application.external_reference == reference and application.status != "prepared":
        return
    if application.status != "prepared":
        raise HTTPException(409, "This application has already been submitted.")
    evidence_for(db, application.student_id, application.kind)
    receipt = gateway.record_submission(application.id, reference)
    application.external_reference = receipt.external_reference
    application.status = "submitted"
    record_change(db, actor.id, "licence.submitted", "licence_application", application.id)
    db.commit()


def latest_attempt(db: Session, application: Application) -> TestAttempt | None:
    return db.scalar(select(TestAttempt).filter_by(application_id=application.id)
                     .order_by(TestAttempt.number.desc()).limit(1))


def schedule(db: Session, application: Application, data: Appointment, actor: Account) -> None:
    previous = latest_attempt(db, application)
    if previous and application.status == "scheduled":
        if previous.starts_at == data.starts_at and previous.location == data.location and previous.booking_id == data.booking_id:
            return
        raise HTTPException(409, "A test appointment is already recorded.")
    if application.status not in {"submitted", "failed"}:
        raise HTTPException(409, "Submit the application or record a failed result before scheduling.")
    if previous is not None and data.starts_at <= previous.starts_at:
        raise HTTPException(409, "A retest must follow the previous attempt.")
    reservation = None
    if application.kind == LicenceKind.DRIVING:
        registration = require_registration(db, application.student_id, application.category)
        require_driving_readiness(db, registration, on=data.starts_at.date())
        if data.booking_id is None:
            raise HTTPException(422, "A driving test requires a vehicle and instructor reservation.")
        reservation = operations.test_booking(
            db, data.booking_id, application.student_id, application.category, data.starts_at,
        )
        if db.scalar(select(TestAttempt.id).filter_by(booking_id=data.booking_id)) is not None:
            raise HTTPException(409, "This reservation already belongs to a test attempt.")
    elif data.booking_id is not None:
        raise HTTPException(422, "Learner licence tests do not use a fleet reservation.")
    db.add(TestAttempt(
        application_id=application.id, number=(previous.number + 1 if previous else 1),
        starts_at=data.starts_at, location=data.location,
        booking_id=reservation["id"] if reservation else None,
        vehicle_id=reservation["vehicle_id"] if reservation else None,
        instructor_id=reservation["instructor_id"] if reservation else None,
    ))
    notify_student(db, application.student_id, "test_appointment", "Test scheduled",
                   f"{application.kind.title()} test at {data.location} on {data.starts_at.isoformat()}.")
    application.status = "scheduled"
    record_change(db, actor.id, "licence.test_scheduled", "licence_application", application.id)
    if reservation:
        record_change(db, actor.id, "booking.assigned_to_test", "booking", reservation["id"])
    db.commit()


def record_result(db: Session, application: Application, data: Result, actor: Account) -> None:
    attempt = latest_attempt(db, application)
    if attempt is None or attempt.number != data.attempt_number:
        raise HTTPException(409, "Select the latest test attempt before recording a result.")
    reason = data.failure_reason if data.outcome == "failed" else None
    if attempt.outcome == data.outcome and attempt.failure_reason == reason:
        return
    if application.status != "scheduled":
        raise HTTPException(409, "An open test appointment is required.")
    if attempt.starts_at > datetime.now(UTC):
        raise HTTPException(409, "Record the result after the scheduled test begins.")
    if application.kind == LicenceKind.DRIVING:
        student = db.get(Student, application.student_id)
        student.test_at = attempt.starts_at
        student.test_result = "pass" if data.outcome == "passed" else "fail"
    attempt.outcome = data.outcome
    attempt.failure_reason = reason
    application.status = data.outcome
    record_change(db, actor.id, "licence.test_" + data.outcome, "licence_application", application.id)
    db.commit()


def issue(db: Session, application: Application, data: VerifyLicence, actor: Account) -> None:
    existing = db.get(IssuedLicence, application.id)
    if existing and all(getattr(existing, key) == value for key, value in data.model_dump().items()):
        return
    if application.status != "passed":
        raise HTTPException(409, "A passing test result is required.")
    current = documents.verified_documents(db, application.student_id)
    expected = DocumentKind.LEARNER_LICENCE if application.kind == LicenceKind.LEARNER else DocumentKind.DRIVING_LICENCE
    if expected not in current or current[expected].id != data.document_id:
        raise HTTPException(409, "Select the current verified licence document.")
    db.add(IssuedLicence(application_id=application.id, verified_by=actor.id, **data.model_dump()))
    application.status = "issued"
    record_change(db, actor.id, "licence.issued", "licence_application", application.id)
    db.commit()


def practical_eligibility(db: Session, student_id: int, category: str, *, on: date | None = None) -> Eligibility:
    day = on or datetime.now(UTC).date()
    registration = db.scalar(select(Registration).filter_by(student_id=student_id, category=category))
    if registration is None or registration.status != "approved":
        return Eligibility(eligible=False, reason="Registration for this category must be approved.")
    issued = db.scalar(select(IssuedLicence).join(Application).where(
        Application.student_id == student_id, Application.category == category,
        Application.kind == LicenceKind.LEARNER, Application.status == "issued",
        IssuedLicence.valid_from <= day, IssuedLicence.valid_until >= day,
    ))
    verified = documents.verified_documents(db, student_id).get(DocumentKind.LEARNER_LICENCE)
    if issued is None or verified is None or issued.document_id != verified.id or (
        verified.expires_on is not None and verified.expires_on < day
    ):
        return Eligibility(eligible=False, reason="A verified, valid learner licence for this category is required.")
    return Eligibility(eligible=True)


def read_application(db: Session, application: Application) -> ApplicationView:
    attempts = db.scalars(select(TestAttempt).filter_by(application_id=application.id)
                          .order_by(TestAttempt.number)).all()
    licence = db.get(IssuedLicence, application.id)
    return ApplicationView(
        id=application.id, student_id=application.student_id, category=application.category, kind=application.kind,
        status=application.status, external_reference=application.external_reference,
        created_at=application.created_at, attempts=[AttemptView.model_validate(row) for row in attempts],
        licence=VerifyLicence.model_validate(licence, from_attributes=True) if licence else None,
        pending_requirements=NEXT_REQUIREMENTS[application.status],
    )
