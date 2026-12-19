"""Admit walk-in, parent-assisted, trial and returning learners in one transaction.

Services flush; the endpoint commits. A failed course check or duplicate
registration leaves no profile, registration or enquiry change behind.
"""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.integrations import operations
from app.modules.enquiries.models import Enquiry
from app.modules.enquiries.service import EnquiryNotFound, get_enquiry
from app.modules.identity.models import Account, OperationsAccount
from app.modules.students import service
from app.modules.students.models import Registration, Student
from app.modules.students.phone import digits_only, lock_phone, matching_students
from app.modules.students.schemas import (
    AdmissionInput,
    EnquiryMatch,
    LearnerMatch,
    LookupResult,
    ReviewInput,
)


def _pattern(digits: str) -> str:
    """Match digits separated by spaces, dashes or a country-code prefix in stored numbers."""
    return "%" + "%".join(digits) + "%"


def admit(db: Session, actor: Account, data: AdmissionInput) -> tuple[Student, bool]:
    phone = digits_only(data.phone)
    email = data.email.casefold() if data.email else None
    trial = data.path == "trial"

    enquiry: Enquiry | None = None
    if data.enquiry_id is not None:
        try:
            enquiry = get_enquiry(db, data.enquiry_id)
        except EnquiryNotFound as exc:
            raise HTTPException(404, "Enquiry not found.") from exc

    created = False
    if data.student_id is not None:
        student = db.get(Student, data.student_id, with_for_update=True)
        if student is None:
            raise HTTPException(404, "Learner profile not found.")
    else:
        lock_phone(db, phone)
        if matching_students(db, phone) and not data.allow_duplicate_phone:
            raise HTTPException(409, "A learner with this phone number already exists. "
                                     "Reuse that learner or confirm a separate profile.")
        if email and db.scalar(select(OperationsAccount.id).where(OperationsAccount.email == email)):
            raise HTTPException(409, "Another profile already uses this email address.")
        profile = OperationsAccount(name=data.name, role="student", email=email)
        db.add(profile)
        db.flush()
        student = Student(id=profile.id, phone=phone)
        db.add(student)
        db.flush()
        created = True

    awarded = {assignment.category: assignment.course_id for assignment in data.courses}
    for category, course_id in awarded.items():
        course = db.execute(operations.matching_courses(db, category).where(
            operations.courses.c.id == course_id)).first()
        if course is None:
            raise HTTPException(409, "Select an active course for this category.")

    if enquiry is not None:
        _check_enquiry(enquiry, student, trial)

    for category in sorted(data.categories):
        record = db.scalar(select(Registration).filter_by(
            student_id=student.id, category=category).with_for_update())
        label = category.replace("_", " ")
        if record is not None and record.status == "trial_requested" and not trial:
            raise HTTPException(409, f"This learner has a {label} trial in progress. Convert the trial instead.")
        if record is not None and record.status != "rejected":
            raise HTTPException(409, f"This learner already has an active {label} registration.")
        if record is None:
            record = Registration(student_id=student.id, category=category, status="submitted")
            db.add(record)
            db.flush()
        service.transition(db, record, actor, "trial_requested" if trial else "submitted")
        if category in awarded:
            service.decide(db, record, actor, ReviewInput(status="approved", course_id=awarded[category]))

    if enquiry is not None:
        _link_enquiry(enquiry, student, trial)
    return student, created


def _check_enquiry(enquiry: Enquiry, student: Student, trial: bool) -> None:
    if enquiry.status == "open":
        return
    # A lead that already took a trial may move on to an enrolment with the same profile.
    if (enquiry.status == "converted" and enquiry.converted_kind == "trial" and not trial
            and enquiry.converted_student_id == student.id):
        return
    raise HTTPException(409, "This enquiry is already closed or converted.")


def _link_enquiry(enquiry: Enquiry, student: Student, trial: bool) -> None:
    now = datetime.now(UTC)
    enquiry.status = "converted"
    enquiry.converted_student_id = student.id
    enquiry.converted_kind = "trial" if trial else "enrolment"
    enquiry.converted_at = enquiry.converted_at or now
    if trial:
        enquiry.trial_converted_at = enquiry.trial_converted_at or now
    enquiry.follow_up_at = None
    enquiry.updated_at = now


def lookup(db: Session, query: str) -> LookupResult:
    """Find existing learners and enquiries before a new record is created."""
    text = query.strip()
    digits = digits_only(text)
    pattern = f"%{text}%"
    conditions = [OperationsAccount.name.ilike(pattern), OperationsAccount.email.ilike(pattern)]
    enquiry_conditions = [Enquiry.name.ilike(pattern), Enquiry.email.ilike(pattern)]
    if len(digits) >= 5:
        # Compare the national part so '+91…' and bare numbers find the same person.
        key = digits[-10:]
        conditions.append(Student.phone.ilike(_pattern(key)))
        enquiry_conditions.append(Enquiry.phone.ilike(_pattern(key)))

    learner_rows = db.execute(
        select(Student, OperationsAccount)
        .join(OperationsAccount, OperationsAccount.id == Student.id)
        .where(or_(*conditions)).order_by(OperationsAccount.name, Student.id).limit(10)
    ).all()
    registrations: dict[int, list[str]] = {}
    if learner_rows:
        for row in db.scalars(select(Registration).where(
                Registration.student_id.in_([student.id for student, _ in learner_rows]))):
            registrations.setdefault(row.student_id, []).append(f"{row.category}:{row.status}")
    learners = [
        LearnerMatch(
            id=student.id, display_name=profile.name, phone=student.phone, email=profile.email,
            has_account=student.account_id is not None,
            registrations=sorted(registrations.get(student.id, [])),
        )
        for student, profile in learner_rows
    ]
    enquiries = [
        EnquiryMatch(id=row.id, name=row.name, phone=row.phone, email=row.email,
                     status=row.status, source=row.source)
        for row in db.scalars(select(Enquiry).where(or_(*enquiry_conditions))
                              .order_by(Enquiry.created_at.desc(), Enquiry.id.desc()).limit(10))
    ]
    return LookupResult(learners=learners, enquiries=enquiries)
