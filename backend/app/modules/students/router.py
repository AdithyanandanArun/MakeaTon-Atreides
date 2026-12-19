"""Expose student registration and staff review workflows."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.api.contracts import Page
from app.api.dependencies import CurrentUser, DatabaseSession, require_roles
from app.core.pagination import Pagination
from app.integrations import operations
from app.modules.identity.models import Account, Role
from app.modules.students import service
from app.modules.students.models import Category, Student
from app.modules.students.schemas import ApplicationInput, ProfileInput, ReviewInput, StudentRecord

router = APIRouter(prefix="/students", tags=["students"])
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


@router.get("", response_model=Page[StudentRecord])
def list_students(db: DatabaseSession, actor: RegistrationStaff, page: Paged,
                  search: Annotated[str, Query(max_length=120)] = ""):
    query = select(Student).join(Account, Account.id == Student.account_id)
    if search.strip():
        value = search.strip()
        query = query.where(or_(Account.display_name.icontains(value, autoescape=True),
                                Account.email.icontains(value, autoescape=True),
                                Student.phone.icontains(value, autoescape=True)))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    students = db.scalars(query.order_by(Student.id.desc()).offset(page.offset).limit(page.page_size))
    return Page[StudentRecord](items=[service.read_record(db, row) for row in students],
                               page=page.page, page_size=page.page_size, total=total or 0)


@router.get("/{student_id}", response_model=StudentRecord)
def get_record(student_id: int, db: DatabaseSession, actor: CurrentUser):
    return service.read_record(db, service.get_student(db, student_id, actor, training_access=True))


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
