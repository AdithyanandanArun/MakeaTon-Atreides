"""Advance licence applications from verified documents through issuance."""

from datetime import UTC, date, datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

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
    missing = [item for item in required if item not in verified]
    if missing:
        raise HTTPException(409, "Verify these documents first: " + ", ".join(missing))
    return [verified[item] for item in required]


def prepare(db: Session, student: Student, data: PrepareApplication) -> Application:
    documents.lock_student(db, student.id)
    require_registration(db, student.id, data.category)
    if data.kind != LicenceKind.LEARNER:
        raise HTTPException(422, "Use learner licence preparation.")
    application = db.scalar(select(Application).filter_by(
        student_id=student.id, category=data.category, kind=data.kind,
    ))
    if application is not None:
        return application
    verified = evidence_for(db, student.id, data.kind)
    application = Application(student_id=student.id, category=data.category, kind=data.kind)
    db.add(application)
    db.flush()
    db.add_all([ApplicationEvidence(application_id=application.id, document_id=item.id) for item in verified])
    db.commit()
    return application


def get_application(db: Session, student_id: int, application_id: int, *, lock: bool = False) -> Application:
    query = select(Application).filter_by(id=application_id, student_id=student_id)
    application = db.scalar(query.with_for_update() if lock else query)
    if application is None:
        raise HTTPException(404, "Licence application not found.")
    return application


def record_submission(db: Session, application: Application, reference: str) -> None:
    if application.external_reference == reference and application.status != "prepared":
        return
    if application.status != "prepared":
        raise HTTPException(409, "This application has already been submitted.")
    evidence_for(db, application.student_id, application.kind)
    application.external_reference = reference
    application.status = "submitted"
    db.commit()


def latest_attempt(db: Session, application: Application) -> TestAttempt | None:
    return db.scalar(select(TestAttempt).filter_by(application_id=application.id)
                     .order_by(TestAttempt.number.desc()).limit(1))


def schedule(db: Session, application: Application, data: Appointment) -> None:
    previous = latest_attempt(db, application)
    if previous and application.status == "scheduled":
        if previous.starts_at == data.starts_at and previous.location == data.location and previous.booking_id == data.booking_id:
            return
        raise HTTPException(409, "A test appointment is already recorded.")
    if application.status not in {"submitted", "failed"}:
        raise HTTPException(409, "Submit the application or record a failed result before scheduling.")
    if data.booking_id is not None:
        raise HTTPException(422, "Learner licence tests do not use a fleet reservation.")
    db.add(TestAttempt(
        application_id=application.id, number=(previous.number + 1 if previous else 1),
        starts_at=data.starts_at, location=data.location,
    ))
    application.status = "scheduled"
    db.commit()


def record_result(db: Session, application: Application, data: Result) -> None:
    attempt = latest_attempt(db, application)
    reason = data.failure_reason if data.outcome == "failed" else None
    if attempt and attempt.outcome == data.outcome and attempt.failure_reason == reason:
        return
    if attempt is None or application.status != "scheduled":
        raise HTTPException(409, "An open test appointment is required.")
    if attempt.starts_at > datetime.now(UTC):
        raise HTTPException(409, "Record the result after the scheduled test begins.")
    attempt.outcome = data.outcome
    attempt.failure_reason = reason
    application.status = data.outcome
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
