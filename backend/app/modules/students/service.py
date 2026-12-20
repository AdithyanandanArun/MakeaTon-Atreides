"""Keep registration transitions and record permissions consistent."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.integrations import operations
from app.modules.audit.service import is_assigned, record_change
from app.modules.enquiries.models import Enquiry
from app.modules.identity.models import Account, OperationsAccount, Role
from app.modules.learning.models import LearningCourseEnrolment
from app.modules.notifications.service import notify_student
from app.modules.students.models import Registration, RegistrationEvent, Student
from app.modules.students.phone import digits_only, lock_phone, matching_students
from app.modules.students.schemas import (
    ApplicationInput,
    EventView,
    RegistrationView,
    ReviewInput,
    StudentRecord,
)

REGISTRATION_STAFF = (Role.ADMINISTRATOR, Role.MANAGER, Role.TECHNICAL_STAFF)
PENDING = {
    "trial_requested": ["Complete trial and request conversion"],
    "submitted": ["Staff review and course assignment"],
    "rejected": ["Review the rejection reason and resubmit"],
    "approved": [],
}


def my_profile(db: Session, actor: Account, *, lock: bool = False) -> Student:
    query = select(Student).where(Student.account_id == actor.id)
    student = db.scalar(query.with_for_update() if lock else query)
    if student is None:
        raise HTTPException(404, "Student profile not found.")
    return student


def upsert_profile(db: Session, actor: Account, phone: str) -> Student:
    statement = insert(Student).values(id=actor.operations_id, account_id=actor.id, phone=phone)
    statement = statement.on_conflict_do_update(
        index_elements=[Student.account_id], set_={"phone": statement.excluded.phone},
    ).returning(Student)
    student = db.scalars(statement).one()
    db.commit()
    return student


def get_student(db: Session, student_id: int, actor: Account, *, training_access: bool = False) -> Student:
    student = db.get(Student, student_id)
    if student is None:
        raise HTTPException(404, "Student profile not found.")
    if actor.role not in REGISTRATION_STAFF and student.account_id != actor.id:
        if not training_access or not is_assigned(db, actor, student.id):
            raise HTTPException(404, "Student profile not found.")
    return student


def transition(db: Session, record: Registration, actor: Account, status: str, reason: str | None = None):
    if status == "trial_requested":
        db.get(Student, record.student_id).trial_at = datetime.now(UTC)
    record.status = status
    db.flush()
    record_change(db, actor.id, "registration." + status, "registration", record.id)
    notify_student(db, record.student_id, "registration", "Registration updated",
                   f"{record.category.replace('_', ' ')} registration: {status.replace('_', ' ')}.")
    db.add(RegistrationEvent(registration_id=record.id, actor_id=actor.id, status=status, reason=reason))


def submit(db: Session, student: Student, actor: Account, data: ApplicationInput) -> None:
    for category in sorted(data.categories):
        record = db.scalar(select(Registration).filter_by(student_id=student.id, category=category))
        status = "trial_requested" if data.path == "trial" else "submitted"
        if record is None:
            record = Registration(student_id=student.id, category=category, status=status)
            db.add(record)
        elif record.status != "rejected":
            if record.status == status:
                continue
            raise HTTPException(409, "This category already has an active registration.")
        if status == "trial_requested":
            record.trial_booking_id = None
            record.enquiry_id = None
        transition(db, record, actor, status)
    db.commit()


def registration_for(db: Session, student: Student, registration_id: int) -> Registration:
    # Serialize admission and approval for this learner before taking registration or lead locks.
    db.execute(select(Student.id).where(Student.id == student.id).with_for_update()).scalar_one()
    record = db.scalar(select(Registration).filter_by(
        id=registration_id, student_id=student.id,
    ).with_for_update())
    if record is None:
        raise HTTPException(404, "Registration not found.")
    return record


def convert_trial(db: Session, student: Student, record: Registration, booking_id: int, actor: Account):
    if record.status == "submitted" and record.trial_booking_id == booking_id:
        return
    if record.status != "trial_requested":
        raise HTTPException(409, "This application is not awaiting a trial conversion.")
    operations.completed_trial(db, student.id, record.category, booking_id)
    record.trial_booking_id = booking_id
    transition(db, record, actor, "submitted")
    db.commit()


def review(db: Session, record: Registration, actor: Account, data: ReviewInput) -> None:
    decide(db, record, actor, data)
    db.commit()


def decide(db: Session, record: Registration, actor: Account, data: ReviewInput) -> None:
    """Approve or reject a submitted registration without committing, so admissions stay atomic."""
    if record.status != "submitted":
        raise HTTPException(409, "Only submitted registrations can be reviewed.")
    if data.status == "approved":
        courses = operations.matching_courses(db, record.category)
        course = db.execute(courses.where(operations.courses.c.id == data.course_id)).first()
        if data.course_id == record.requested_course_id:
            from app.modules.courses.models import Course
            from app.modules.courses.service import evaluate_eligibility

            selected = db.get(Course, data.course_id, with_for_update={"read": True})
            if selected is None or not selected.active:
                raise HTTPException(409, "The requested course is no longer available.")
            if not evaluate_eligibility(
                db, student_id=record.student_id, course_id=selected.id, vehicle_categories=[record.category],
            ).eligible:
                raise HTTPException(409, "The requested course prerequisites are no longer met.")
            course = selected
        if course is None:
            raise HTTPException(409, "Select an active course for this category.")
        record.course_id = data.course_id
        student = db.get(Student, record.student_id)
        student.enrolled_at = student.enrolled_at or datetime.now(UTC)
        if record.enquiry_id is not None and record.trial_booking_id is not None:
            # One learner can have several independent trial leads. Advance only
            # the one recorded at admission, retaining its initial trial date.
            lead = db.get(Enquiry, record.enquiry_id, with_for_update=True)
            if lead and lead.converted_student_id == student.id and lead.converted_kind == "trial":
                lead.converted_kind = "enrolment"
                lead.updated_at = datetime.now(UTC)
        enrolment = insert(LearningCourseEnrolment).values(
            student_id=str(student.id), course_id=str(record.course_id),
            vehicle_category="both" if course.category == "combined" else record.category,
        )
        db.execute(enrolment.on_conflict_do_update(
            index_elements=["student_id", "course_id"], set_={"status": "active"},
        ))
    transition(db, record, actor, data.status, data.reason)


def read_record(db: Session, student: Student) -> StudentRecord:
    from app.modules.courses.models import Course

    account = db.get(OperationsAccount, student.id)
    registrations = db.scalars(select(Registration).filter_by(student_id=student.id)
                               .order_by(Registration.id)).all()
    history: dict[int, list[EventView]] = {record.id: [] for record in registrations}
    requested_course_ids = {record.requested_course_id for record in registrations if record.requested_course_id}
    requested_names = dict(db.execute(select(Course.id, Course.name).where(
        Course.id.in_(requested_course_ids)
    )).all()) if requested_course_ids else {}
    if history:
        events = db.scalars(select(RegistrationEvent)
                            .where(RegistrationEvent.registration_id.in_(history))
                            .order_by(RegistrationEvent.id)).all()
        for event in events:
            history[event.registration_id].append(EventView.model_validate(event))
    return StudentRecord(
        id=student.id, account_id=student.account_id, phone=student.phone,
        created_at=student.created_at, display_name=account.name,
        registrations=[
            RegistrationView(
                id=record.id, category=record.category, status=record.status, course_id=record.course_id,
                requested_course_id=record.requested_course_id,
                requested_course_name=requested_names.get(record.requested_course_id),
                requested_extra_lessons=record.requested_extra_lessons,
                trial_booking_id=record.trial_booking_id, pending_requirements=PENDING[record.status],
                history=history[record.id],
            )
            for record in registrations
        ],
    )


def convert(db: Session, name: str, phone: str, kind: str, *, student_id: int | None = None,
            create_new: bool = False) -> Student:
    """Reuse the one learner profile for a phone number, or require an explicit choice.

    Several profiles can share a number (for example a parent's phone), so an
    ambiguous match is refused instead of silently merging two people.
    """
    digits = digits_only(phone)
    if not digits or kind not in ("trial", "enrolment"):
        raise HTTPException(422, "Invalid conversion details")
    if student_id is not None:
        student = db.get(Student, student_id, with_for_update=True)
        if student is None:
            raise HTTPException(404, "Learner profile not found.")
    elif create_new:
        student = None
    else:
        lock_phone(db, digits)
        matches = matching_students(db, digits)
        if len(matches) > 1:
            raise HTTPException(409, "Several learner profiles use this phone number. Choose the learner to reuse.")
        student = matches[0] if matches else None
    if student is None:
        account = OperationsAccount(name=name, role="student")
        db.add(account)
        db.flush()
        student = Student(id=account.id, phone=digits)
        db.add(student)
    if kind == "trial" and not student.trial_at:
        student.trial_at = datetime.now(UTC)
    if kind == "enrolment" and not student.enrolled_at:
        student.enrolled_at = datetime.now(UTC)
    db.flush()
    return student
