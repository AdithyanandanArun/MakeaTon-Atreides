"""Expose student registration, admission, activation, consent and staff review workflows."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app.api.contracts import Page
from app.api.dependencies import CurrentUser, DatabaseSession, require_roles
from app.core.pagination import Pagination
from app.integrations import operations
from app.modules.families.router import router as guardian_router
from app.modules.identity import invitations
from app.modules.identity.models import Account, OperationsAccount, Role
from app.modules.identity.schemas import InvitationIssued
from app.modules.students import admission, service, signatures
from app.modules.students.course_selection import router as course_selection_router
from app.modules.students.setup import router as setup_router
from app.modules.students.models import Category, Registration, RegistrationEvent, Student
from app.modules.students.schemas import (
    ActivationInvitationInput,
    AdmissionInput,
    AdmissionResult,
    ApplicationInput,
    SignatureInput,
    EnrolmentFormView,
    LookupResult,
    ProfileInput,
    ReviewInput,
    SignatureView,
    StudentRecord,
)

router = APIRouter(prefix="/students", tags=["students"])
router.include_router(setup_router)
router.include_router(course_selection_router)
StudentActor = Annotated[Account, Depends(require_roles(Role.STUDENT))]
RegistrationStaff = Annotated[Account, Depends(require_roles(*service.REGISTRATION_STAFF))]
Paged = Annotated[Pagination, Depends()]


class TrialConversion(BaseModel):
    booking_id: int = Field(gt=0)


class CourseOption(BaseModel):
    id: int
    name: str


@router.get("/me", response_model=StudentRecord)
def my_record(db: DatabaseSession, actor: StudentActor):
    return service.read_record(db, service.my_profile(db, actor))


@router.put("/me", response_model=StudentRecord)
def save_profile(data: ProfileInput, db: DatabaseSession, actor: StudentActor):
    return service.read_record(db, service.upsert_profile(db, actor, data.phone))


@router.post("/me/registrations", response_model=StudentRecord)
def submit(data: ApplicationInput, db: DatabaseSession, actor: StudentActor):
    student = service.my_profile(db, actor, lock=True)
    service.submit(db, student, actor, data)
    return service.read_record(db, student)


@router.get("/course-options", response_model=list[CourseOption])
def course_options(category: Category, db: DatabaseSession, actor: RegistrationStaff):
    query = operations.matching_courses(db, category)
    return [CourseOption(id=row.id, name=row.name) for row in db.execute(
        query.order_by(operations.courses.c.name, operations.courses.c.id)
    )]


# Literal paths below must stay ahead of /{student_id} so they are never read as learner IDs.

@router.get("/lookup", response_model=LookupResult)
def lookup_people(db: DatabaseSession, actor: RegistrationStaff,
                  q: Annotated[str, Query(min_length=2, max_length=120)]):
    """Check learners and enquiries by name, email or phone before creating a new record."""
    return admission.lookup(db, q)


@router.post("/admissions", status_code=201, response_model=AdmissionResult)
def admit_learner(data: AdmissionInput, db: DatabaseSession, actor: RegistrationStaff):
    """Walk-in, parent-assisted, trial or returning admission in one transaction."""
    try:
        student, created = admission.admit(db, actor, data)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "This admission conflicts with an existing record. Search again and retry.") from exc
    return AdmissionResult(student=service.read_record(db, student), created_profile=created)


@router.get("/enrolment-form", response_model=EnrolmentFormView)
def current_enrolment_form(actor: CurrentUser):
    """The declaration text a signer must read before signing; versions are never edited in place."""
    return signatures.form_view()


@router.get("", response_model=Page[StudentRecord])
def list_students(db: DatabaseSession, actor: RegistrationStaff, page: Paged,
                  search: Annotated[str, Query(max_length=120)] = ""):
    """Walk-in learners without a login are listed too; accounts are optional."""
    query = select(Student).join(OperationsAccount, OperationsAccount.id == Student.id)
    if search.strip():
        value = search.strip()
        query = query.where(or_(OperationsAccount.name.icontains(value, autoescape=True),
                                OperationsAccount.email.icontains(value, autoescape=True),
                                Student.phone.icontains(value, autoescape=True)))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    students = db.scalars(query.order_by(Student.id.desc()).offset(page.offset).limit(page.page_size))
    return Page[StudentRecord](items=[service.read_record(db, row) for row in students],
                               page=page.page, page_size=page.page_size, total=total or 0)


@router.get("/{student_id}/setup")
def registration_setup(student_id: int, db: DatabaseSession, actor: RegistrationStaff):
    student = service.get_student(db, student_id, actor)
    return student.setup or {}


@router.get("/{student_id}", response_model=StudentRecord)
def get_record(student_id: int, db: DatabaseSession, actor: CurrentUser):
    return service.read_record(db, service.get_student(db, student_id, actor, training_access=True))


@router.post("/{student_id}/activation-invitation", status_code=201, response_model=InvitationIssued)
def issue_activation(student_id: int, data: ActivationInvitationInput, db: DatabaseSession,
                     actor: RegistrationStaff):
    """Give a walk-in learner a one-time link to create their own login; staff never set the password."""
    student = service.get_student(db, student_id, actor)
    if student.account_id is not None:
        raise HTTPException(409, "This learner already has a login.")
    if data.email and db.scalar(select(Account.id).where(Account.email == data.email.casefold())):
        raise HTTPException(409, "An account already uses that email address.")
    profile = db.get(OperationsAccount, student.id)
    invitation, token = invitations.issue(db, profile, "student", actor.id, email=data.email)
    db.commit()
    return InvitationIssued(id=invitation.id, purpose="student", token=token,
                            expires_at=invitation.expires_at, email=invitation.email)


@router.post("/{student_id}/enrolment-signatures", status_code=201, response_model=SignatureView)
def sign_enrolment(student_id: int, data: SignatureInput, db: DatabaseSession, actor: CurrentUser):
    """Learner, linked guardian or in-person staff record a timestamped signature on the current form."""
    student = db.get(Student, student_id)
    if student is None:
        raise HTTPException(404, "Student profile not found.")
    record = signatures.sign(db, actor, student, data)
    db.commit()
    return next(row for row in signatures.list_for_student(db, actor, student) if row.id == record.id)


@router.get("/{student_id}/enrolment-signatures", response_model=list[SignatureView])
def list_enrolment_signatures(student_id: int, db: DatabaseSession, actor: CurrentUser):
    student = db.get(Student, student_id)
    if student is None:
        raise HTTPException(404, "Student profile not found.")
    return signatures.list_for_student(db, actor, student)


@router.get("/{student_id}/enrolment-signatures/{signature_id}/image")
def enrolment_signature_image(student_id: int, signature_id: int, db: DatabaseSession, actor: CurrentUser):
    student = db.get(Student, student_id)
    if student is None:
        raise HTTPException(404, "Student profile not found.")
    return Response(signatures.image_for(db, actor, student, signature_id), media_type="image/png",
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/{student_id}/registrations/{registration_id}/trial")
def trial_booking(student_id: int, registration_id: int, db: DatabaseSession, actor: RegistrationStaff):
    """Prefer the latest completed trial, otherwise show the next active booking."""
    record = db.scalar(select(Registration).filter_by(id=registration_id, student_id=student_id))
    if not record or record.status != "trial_requested":
        raise HTTPException(409, "Refresh the registration before scheduling a trial.")
    requested = db.scalar(select(func.max(RegistrationEvent.occurred_at)).filter_by(
        registration_id=registration_id, status="trial_requested",
    ))
    b = operations.bookings.c
    query = select(b.id, b.status, b.start_at, b.end_at).where(
        b.student_id == student_id, b.category == record.category, b.kind == "trial",
    )
    if requested:
        query = query.where(b.end_at >= requested)
    completed = db.execute(query.where(b.status == "completed").order_by(
        b.start_at.desc(), b.id.desc()).limit(1)).mappings().first()
    if completed:
        return dict(completed)
    active = db.execute(query.where(b.status.in_(("confirmed", "attended"))).order_by(
        b.start_at, b.id).limit(1)).mappings().first()
    return dict(active) if active else None


@router.post("/{student_id}/registrations/{registration_id}/convert", response_model=StudentRecord)
def convert(student_id: int, registration_id: int, data: TrialConversion,
            db: DatabaseSession, actor: CurrentUser):
    student = service.get_student(db, student_id, actor)
    service.convert_trial(db, student, service.registration_for(db, student, registration_id),
                          data.booking_id, actor)
    return service.read_record(db, student)


@router.post("/{student_id}/registrations/{registration_id}/review", response_model=StudentRecord)
def review(student_id: int, registration_id: int, data: ReviewInput,
           db: DatabaseSession, actor: RegistrationStaff):
    student = service.get_student(db, student_id, actor)
    service.review(db, service.registration_for(db, student, registration_id), actor, data)
    return service.read_record(db, student)


# Guardian links, guardian invitations and the parent dashboard live in the families module.
router.include_router(guardian_router)
