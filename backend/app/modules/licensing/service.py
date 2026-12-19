"""Advance licence applications from verified documents through issuance."""

from calendar import monthrange
from datetime import UTC, date, datetime, timedelta
from os import getenv

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations import operations
from app.integrations.rto.gateway import RtoGateway
from app.modules.audit.service import record_change
from app.modules.courses.models import Course, CourseEnrolment, CourseVersion
from app.modules.documents import service as documents
from app.modules.documents.models import Document, DocumentKind
from app.modules.identity.models import REGISTRATION_ROLES, Account, OperationsAccount
from app.modules.instructors.service import SCHOOL
from app.modules.licensing.models import (
    Application,
    ApplicationEvidence,
    IssuedLicence,
    LicenceReview,
    LicenceKind,
    TestAttempt,
)
from app.modules.licensing.schemas import (
    ApplicationView,
    Appointment,
    AttemptView,
    CancelAppointment,
    Eligibility,
    ExistingLicence,
    LicenceReviewInput,
    LicenceReviewView,
    PrepareApplication,
    NextCourseOffer,
    Result,
    VerifyLicence,
)
from app.modules.notifications.schemas import NotificationCreate
from app.modules.notifications.service import notify_student, stage_notification
from app.modules.scheduling.models import Booking
from app.modules.students.models import Registration, Student

WAIT_DAYS = int(getenv("FIRSTGEAR_TEST_WAIT_DAYS", "30"))
VALID_MONTHS = int(getenv("FIRSTGEAR_LEARNER_VALID_MONTHS", "6"))
if not 0 <= WAIT_DAYS <= 365 or not 1 <= VALID_MONTHS <= 120:
    raise ValueError("Invalid driving test waiting period or learner licence validity.")


def learner_expiry(start: date) -> date:
    year, month = divmod(start.month - 1 + VALID_MONTHS, 12)
    year += start.year
    return date(year, month + 1, min(start.day, monthrange(year, month + 1)[1]))


NEXT_REQUIREMENTS = {
    "expired": ["Renew licence"],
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


def evidence_for(db: Session, student_id: int, kind: str, category: str):
    verified = documents.verified_documents(db, student_id)
    required = list(documents.APPLICATION_PROOFS)
    if kind == LicenceKind.DRIVING:
        learner = valid_licence(db, student_id, category, LicenceKind.LEARNER, datetime.now(SCHOOL).date())
        if not learner:
            raise HTTPException(409, "Verify a learner licence for this category first.")
        verified[DocumentKind.LEARNER_LICENCE] = db.get(Document, learner.document_id)
        required.append(DocumentKind.LEARNER_LICENCE)
    missing = [item for item in required if item not in verified]
    if missing:
        raise HTTPException(409, "Verify these documents first: " + ", ".join(missing))
    return [verified[item] for item in required]


def prepare(db: Session, student: Student, data: PrepareApplication, actor: Account) -> Application:
    documents.lock_student(db, student.id)
    registration = require_registration(db, student.id, data.category)
    application = current_application(db, student.id, data.category, data.kind)
    if application is not None:
        return application
    if data.kind == LicenceKind.DRIVING:
        require_driving_readiness(db, registration)
    verified = evidence_for(db, student.id, data.kind, data.category)
    application = Application(student_id=student.id, category=data.category, kind=data.kind, responsible_id=actor.id)
    db.add(application)
    db.flush()
    record_change(db, actor.id, "licence.prepared", "licence_application", application.id)
    db.add_all([ApplicationEvidence(application_id=application.id, document_id=item.id) for item in verified])
    db.commit()
    return application


def practical_requirement(db: Session, registration: Registration) -> int | None:
    # A new catalog version cannot change the terms a learner purchased.
    purchases = db.scalars(select(CourseEnrolment).where(
        CourseEnrolment.student_id == registration.student_id,
        CourseEnrolment.course_id == registration.course_id,
        CourseEnrolment.status != "cancelled",
    ).order_by(CourseEnrolment.purchased_at.desc(), CourseEnrolment.id.desc()))
    for purchase in purchases:
        if registration.category in purchase.vehicle_categories:
            return purchase.credits_total.get(f"{registration.category}:practical", 0)
    return db.scalar(select(operations.courses.c.lesson_count).where(
        operations.courses.c.id == registration.course_id,
    ))


def require_driving_readiness(db: Session, registration: Registration, *, on: date | None = None) -> None:
    eligibility = practical_eligibility(db, registration.student_id, registration.category, on=on)
    if not eligibility.eligible:
        raise HTTPException(409, eligibility.reason)
    operations.require_available(db, operations.courses.name)
    lessons = practical_requirement(db, registration)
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
    evidence_for(db, application.student_id, application.kind, application.category)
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
        if as_utc(previous.starts_at) == data.starts_at and previous.location == data.location and previous.booking_id == data.booking_id:
            return
        raise HTTPException(409, "A test appointment is already recorded.")
    if application.status not in {"submitted", "failed"}:
        raise HTTPException(409, "Submit the application or record a failed result before scheduling.")
    last_result = db.scalar(select(TestAttempt.starts_at).where(
        TestAttempt.application_id == application.id, TestAttempt.outcome == "failed",
    ).order_by(TestAttempt.number.desc()).limit(1))
    if last_result and data.starts_at <= as_utc(last_result):
        raise HTTPException(409, "A retest must follow the previous attempt.")
    reservation = None
    if application.kind == LicenceKind.DRIVING:
        registration = require_registration(db, application.student_id, application.category)
        day = data.starts_at.astimezone(SCHOOL).date()
        require_test_window(db, application.student_id, application.category, day)
        require_driving_readiness(db, registration, on=day)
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
        starts_at=data.starts_at.astimezone(UTC), location=data.location,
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
    if as_utc(attempt.starts_at) > datetime.now(UTC):
        raise HTTPException(409, "Record the result after the scheduled test begins.")
    if application.kind == LicenceKind.DRIVING:
        booking = db.get(Booking, attempt.booking_id, with_for_update=True)
        if not booking or booking.status in {"cancelled", "no_show"}:
            raise HTTPException(409, "A cancelled or missed test cannot receive a result.")
        if (booking.student_id != application.student_id or booking.kind != "test"
                or booking.category != application.category
                or not as_utc(booking.start_at) <= as_utc(attempt.starts_at) < as_utc(booking.end_at)):
            raise HTTPException(409, "The linked reservation no longer matches this appointment.")
        attempt.vehicle_id, attempt.instructor_id = booking.vehicle_id, booking.instructor_id
        student = db.get(Student, application.student_id)
        student.test_at = attempt.starts_at
        student.test_result = "pass" if data.outcome == "passed" else "fail"
    if data.outcome == "passed":
        offer = next_course_offer(db, application, "passed")
        follow_up = "Please share private feedback about your training with the school."
        if offer:
            follow_up += f" Your next step could be {offer.name} ({offer.category.replace('_', ' ')})."
        if application.kind == LicenceKind.DRIVING:
            message = "You passed! Your licence is pending issuance. " + follow_up
        else:
            message = "You passed your learner licence test. " + follow_up
        notify_student(db, application.student_id, "test_appointment", "Test passed", message)
    else:
        practice, retest = failed_test_prompts(application.kind, reason)
        notify_student(db, application.student_id, "test_appointment", "Test result", f"{practice} {retest}")
    attempt.outcome = data.outcome
    attempt.failure_reason = reason
    application.status = data.outcome
    record_change(db, actor.id, "licence.test_" + data.outcome, "licence_application", application.id)
    db.commit()


def failed_test_prompts(kind: str, reason: str | None) -> tuple[str, str]:
    if kind == LicenceKind.DRIVING:
        focus = f" Focus on: {reason}" if reason else ""
        practice = "Arrange focused driving practice with an instructor before rebooking." + focus
    else:
        practice = "Review the learner-test topics you missed before booking another attempt."
    retest = "When ready, record a retest appointment after this attempt; licence, readiness and reservation checks still apply."
    return practice, retest


def next_course_offer(db: Session, application: Application, state: str) -> NextCourseOffer | None:
    """Choose a catalogue course that follows the learner's current licence stage."""
    if state not in {"passed", "issued"}:
        return None

    if application.kind == LicenceKind.LEARNER:
        registration = db.scalar(select(Registration).filter_by(
            student_id=application.student_id, category=application.category, status="approved",
        ))
        course = db.get(Course, registration.course_id) if registration and registration.course_id else None
        if course and course.active:
            return NextCourseOffer(
                course_id=course.id, name=course.name, category=application.category,
                price=course.price, reason="Continue your assigned driving course after your learner test; a valid learner licence is required for practical training.",
            )
        return None

    other_registrations = db.scalars(select(Registration).where(
        Registration.student_id == application.student_id,
        Registration.status == "approved",
        Registration.category != application.category,
    ).order_by(Registration.category, Registration.id))
    for registration in other_registrations:
        if valid_licence(db, application.student_id, registration.category,
                         LicenceKind.DRIVING, datetime.now(SCHOOL).date()):
            continue
        course = db.get(Course, registration.course_id) if registration.course_id else None
        if course and course.active:
            return NextCourseOffer(
                course_id=course.id, name=course.name, category=registration.category,
                price=course.price, reason="Explore training for your other approved vehicle category.",
            )

    if state == "issued" and valid_licence(
        db, application.student_id, application.category, LicenceKind.DRIVING,
        datetime.now(SCHOOL).date(),
    ):
        courses = db.scalars(select(Course).where(
            Course.active.is_(True), Course.additional.is_(True),
            Course.category.in_((application.category, "combined")),
        ).order_by(Course.name, Course.id))
        for course in courses:
            version = db.scalar(select(CourseVersion).where(
                CourseVersion.course_id == course.id,
            ).order_by(CourseVersion.version.desc()).limit(1))
            if (version and application.category in version.vehicle_categories
                    and "valid_driving_licence" in version.prerequisites):
                return NextCourseOffer(
                    course_id=course.id, name=course.name, category=application.category,
                    price=course.price, reason="Your issued licence makes this refresher course a relevant next step.",
                )
    return None


def submit_review(db: Session, application: Application, data: LicenceReviewInput, actor: Account) -> LicenceReview:
    attempt = latest_attempt(db, application)
    if application.status not in {"passed", "issued"} or not attempt or attempt.outcome != "passed":
        raise HTTPException(409, "A passed test is required before submitting feedback.")
    existing = db.get(LicenceReview, application.id, with_for_update=True)
    if existing:
        if existing.rating == data.rating and existing.feedback == data.feedback:
            return existing
        raise HTTPException(409, "Feedback has already been submitted for this application.")
    review = LicenceReview(
        application_id=application.id, rating=data.rating, feedback=data.feedback,
        submitted_by=actor.id,
    )
    db.add(review)
    record_change(db, actor.id, "licence.review_submitted", "licence_application", application.id)
    db.commit()
    return review


def issue(db: Session, application: Application, data: VerifyLicence, actor: Account) -> None:
    existing = db.get(IssuedLicence, application.id)
    if existing and all(getattr(existing, key) == value for key, value in data.model_dump().items()):
        return
    attempt = latest_attempt(db, application)
    if application.status != "passed" or not attempt or attempt.outcome != "passed":
        raise HTTPException(409, "A passing test result is required.")
    if data.valid_from < as_utc(attempt.starts_at).astimezone(SCHOOL).date():
        raise HTTPException(422, "The licence cannot start before the passing test date.")
    validate_validity(application.kind, data)
    current = documents.verified_documents(db, application.student_id)
    expected = DocumentKind.LEARNER_LICENCE if application.kind == LicenceKind.LEARNER else DocumentKind.DRIVING_LICENCE
    if expected not in current or current[expected].id != data.document_id:
        raise HTTPException(409, "Select the current verified licence document.")
    if current[expected].expires_on and current[expected].expires_on < data.valid_until:
        raise HTTPException(409, "The licence must not outlast its verified document.")
    db.add(IssuedLicence(application_id=application.id, verified_by=actor.id, **data.model_dump()))
    application.status = "issued"
    record_change(db, actor.id, "licence.issued", "licence_application", application.id)
    db.commit()


def practical_eligibility(db: Session, student_id: int, category: str, *, on: date | None = None) -> Eligibility:
    day = on or datetime.now(SCHOOL).date()
    registration = db.scalar(select(Registration).filter_by(student_id=student_id, category=category))
    if registration is None or registration.status != "approved":
        return Eligibility(eligible=False, reason="Registration for this category must be approved.")
    if not any(valid_licence(db, student_id, category, kind, day) for kind in LicenceKind):
        return Eligibility(eligible=False, reason="A verified, valid learner or driving licence for this category is required.")
    return Eligibility(eligible=True)


def as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def validate_validity(kind: str, data: VerifyLicence):
    today = datetime.now(SCHOOL).date()
    if not data.valid_from <= today <= data.valid_until:
        raise HTTPException(422, "Provide a currently valid licence.")
    if kind == LicenceKind.LEARNER and data.valid_until > learner_expiry(data.valid_from):
        raise HTTPException(422, f"Learner licence validity cannot exceed {VALID_MONTHS} months.")


def current_application(db: Session, student_id: int, category: str, kind: str):
    current = db.scalar(select(Application).filter_by(
        student_id=student_id, category=category, kind=kind,
    ).where(Application.status != "expired").with_for_update())
    if current and current.status == "issued":
        licence = db.get(IssuedLicence, current.id)
        if licence and not valid_licence(db, student_id, category, kind, datetime.now(SCHOOL).date()):
            current.status = "expired"
            db.flush()
            return None
    return current


def valid_licence(db: Session, student_id: int, category: str, kind: str, day: date):
    doc_kind = DocumentKind.LEARNER_LICENCE if kind == LicenceKind.LEARNER else DocumentKind.DRIVING_LICENCE
    licence = db.scalar(select(IssuedLicence).join(Application).join(
        Document, Document.id == IssuedLicence.document_id,
    ).where(
        Application.student_id == student_id, Application.category == category,
        Application.kind == kind, Application.status == "issued",
        IssuedLicence.valid_from <= day, IssuedLicence.valid_until >= day,
        Document.student_id == student_id, Document.kind == doc_kind, Document.status == "verified",
        (Document.expires_on.is_(None) | (Document.expires_on >= day)),
    ))
    current = documents.current_documents(db, student_id).get(doc_kind)
    if licence and (not current or current.id != licence.document_id):
        return None
    if licence and kind == LicenceKind.LEARNER and day > learner_expiry(licence.valid_from):
        return None
    return licence


def require_test_window(db: Session, student_id: int, category: str, day: date):
    learner = valid_licence(db, student_id, category, LicenceKind.LEARNER, day)
    if not learner:
        raise HTTPException(409, "A verified learner licence must cover the driving test date.")
    first = learner.valid_from + timedelta(days=WAIT_DAYS)
    if day < first:
        raise HTTPException(409, f"Schedule the driving test on or after {first.isoformat()}.")


def record_existing(db: Session, student: Student, data: ExistingLicence, actor: Account):
    documents.lock_student(db, student.id)
    require_registration(db, student.id, data.category)
    validate_validity(data.kind, data)
    existing = current_application(db, student.id, data.category, data.kind)
    details = data.model_dump(exclude={"kind", "category"})
    if existing:
        licence = db.get(IssuedLicence, existing.id)
        if licence and all(getattr(licence, key) == value for key, value in details.items()):
            return existing
        raise HTTPException(409, "An active application already exists for this category.")
    doc = db.get(Document, data.document_id, with_for_update=True)
    kind = DocumentKind.LEARNER_LICENCE if data.kind == LicenceKind.LEARNER else DocumentKind.DRIVING_LICENCE
    current = documents.verified_documents(db, student.id).get(kind)
    if (not doc or not current or current.id != doc.id or doc.student_id != student.id or doc.kind != kind or doc.status != "verified"
            or (doc.expires_on and doc.expires_on < data.valid_until)):
        raise HTTPException(409, "Select a verified licence document belonging to this student.")
    application = Application(student_id=student.id, kind=data.kind, category=data.category,
                              responsible_id=actor.id, status="issued")
    db.add(application)
    db.flush()
    db.add(IssuedLicence(application_id=application.id, verified_by=actor.id, **details))
    db.add(ApplicationEvidence(application_id=application.id, document_id=doc.id))
    record_change(db, actor.id, "licence.existing_verified", "licence_application", application.id)
    db.commit()
    return application


def cancel(db: Session, application: Application, data: CancelAppointment, actor: Account):
    attempt = latest_attempt(db, application)
    if not attempt or attempt.number != data.attempt_number:
        raise HTTPException(409, "Select the current appointment.")
    if attempt.outcome == "cancelled" and attempt.failure_reason == data.reason:
        return
    if application.status != "scheduled":
        raise HTTPException(409, "Only scheduled appointments can be cancelled.")
    if attempt.booking_id:
        booking = db.get(Booking, attempt.booking_id, with_for_update=True)
        if booking and booking.status != "cancelled":
            raise HTTPException(409, "Cancel the linked test booking first to settle credits.")
    attempt.outcome = "cancelled"
    attempt.failure_reason = data.reason
    application.status = "submitted"
    record_change(db, actor.id, "licence.appointment_cancelled", "licence_application", application.id)
    notify_student(db, application.student_id, "test_appointment", "Appointment cancelled", data.reason)
    db.commit()


def stage_expiry_reminders(db: Session, today: date) -> int:
    rows = db.execute(select(Application, IssuedLicence, OperationsAccount.id).join(IssuedLicence)
                      .outerjoin(Account, (Application.responsible_id == Account.id) & Account.active
                                 & Account.role.in_(REGISTRATION_ROLES))
                      .outerjoin(OperationsAccount, (Account.operations_id == OperationsAccount.id)
                                 & OperationsAccount.active).where(
        Application.status == "issued", IssuedLicence.valid_until.between(today, today + timedelta(days=14)),
    ))
    count = 0
    for application, licence, staff_id in rows:
        key = f"licence:{application.id}:expiry:{licence.valid_until}"
        _, duplicate = stage_notification(db, NotificationCreate(
            recipient_user_id=str(application.student_id), event_type="document_review",
            title="Licence expiry reminder",
            body=f"Your {application.category.replace('_', ' ')} {application.kind} licence expires "
                 f"on {licence.valid_until.isoformat()}. Contact the office to arrange renewal.",
            dedupe_key=key,
        ))
        count += int(not duplicate)
        if staff_id is not None and staff_id != application.student_id:
            _, duplicate = stage_notification(db, NotificationCreate(
                recipient_user_id=str(staff_id), event_type="document_review",
                title="Licence expiry reminder",
                body=f"Student #{application.student_id}'s {application.kind} licence expires "
                     f"on {licence.valid_until.isoformat()}. Follow up about renewal.",
                payload={"application_id": application.id},
                dedupe_key=f"{key}:staff:{staff_id}",
            ))
            count += int(not duplicate)
    return count


def read_application(db: Session, application: Application) -> ApplicationView:
    attempts = db.scalars(select(TestAttempt).filter_by(application_id=application.id)
                          .order_by(TestAttempt.number)).all()
    licence = db.get(IssuedLicence, application.id)
    state = application.status
    if licence and state == "issued" and not valid_licence(
        db, application.student_id, application.category, application.kind, datetime.now(SCHOOL).date()
    ):
        state = "expired"
    last = attempts[-1] if attempts else None
    practice_prompt, retest_prompt = (None, None)
    if state == "failed" and last and last.outcome == "failed":
        practice_prompt, retest_prompt = failed_test_prompts(application.kind, last.failure_reason)
    review = db.get(LicenceReview, application.id)
    return ApplicationView(
        id=application.id, student_id=application.student_id, category=application.category, kind=application.kind,
        responsible_id=application.responsible_id,
        test_eligible_from=licence.valid_from + timedelta(days=WAIT_DAYS)
        if licence and application.kind == LicenceKind.LEARNER else None,
        status=state, external_reference=application.external_reference,
        created_at=application.created_at, attempts=[AttemptView.model_validate(row) for row in attempts],
        licence=VerifyLicence.model_validate(licence, from_attributes=True) if licence else None,
        pending_requirements=NEXT_REQUIREMENTS[state],
        review=LicenceReviewView.model_validate(review) if review else None,
        next_course_offer=next_course_offer(db, application, state),
        practice_prompt=practice_prompt, retest_prompt=retest_prompt,
    )
