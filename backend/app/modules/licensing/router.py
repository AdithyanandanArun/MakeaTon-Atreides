"""Expose student licence status and staff appointment and result workflows."""

from datetime import date

from fastapi import APIRouter
from sqlalchemy import select

from app.api.dependencies import CurrentUser, DatabaseSession
from app.modules.licensing import service
from app.modules.licensing.models import Application
from app.modules.licensing.schemas import ApplicationView, Appointment, Eligibility, PrepareApplication, Result, Submission, VerifyLicence
from app.modules.students.models import Category
from app.modules.students.router import RegistrationStaff
from app.modules.students.service import get_student

router = APIRouter(prefix="/students/{student_id}/licensing", tags=["licensing"])


@router.get("", response_model=list[ApplicationView])
def list_applications(student_id: int, db: DatabaseSession, actor: CurrentUser):
    get_student(db, student_id, actor)
    rows = db.scalars(select(Application).filter_by(student_id=student_id).order_by(Application.id))
    return [service.read_application(db, row) for row in rows]


@router.get("/eligibility/{category}", response_model=Eligibility)
def eligibility(student_id: int, category: Category, db: DatabaseSession, actor: CurrentUser,
                on: date | None = None):
    get_student(db, student_id, actor)
    return service.practical_eligibility(db, student_id, category, on=on)


@router.post("", response_model=ApplicationView)
def prepare(student_id: int, data: PrepareApplication, db: DatabaseSession, actor: RegistrationStaff):
    student = get_student(db, student_id, actor)
    return service.read_application(db, service.prepare(db, student, data))


@router.put("/{application_id}/submission", response_model=ApplicationView)
def record_submission(student_id: int, application_id: int, data: Submission,
                      db: DatabaseSession, actor: RegistrationStaff):
    application = service.get_application(db, student_id, application_id, lock=True)
    service.record_submission(db, application, data.external_reference)
    return service.read_application(db, application)


@router.post("/{application_id}/appointments", response_model=ApplicationView)
def schedule(student_id: int, application_id: int, data: Appointment,
             db: DatabaseSession, actor: RegistrationStaff):
    application = service.get_application(db, student_id, application_id, lock=True)
    service.schedule(db, application, data)
    return service.read_application(db, application)


@router.put("/{application_id}/result", response_model=ApplicationView)
def result(student_id: int, application_id: int, data: Result,
           db: DatabaseSession, actor: RegistrationStaff):
    application = service.get_application(db, student_id, application_id, lock=True)
    service.record_result(db, application, data)
    return service.read_application(db, application)


@router.put("/{application_id}/licence", response_model=ApplicationView)
def issue(student_id: int, application_id: int, data: VerifyLicence, db: DatabaseSession, actor: RegistrationStaff):
    application = service.get_application(db, student_id, application_id, lock=True)
    service.issue(db, application, data, actor)
    return service.read_application(db, application)
