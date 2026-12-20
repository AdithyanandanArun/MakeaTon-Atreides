"""Match the published catalogue to a learner and save their course request."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.api.dependencies import DatabaseSession, require_roles
from app.modules.audit.service import record_change
from app.modules.billing.service import extra_lesson_price
from app.modules.courses import service as courses
from app.modules.courses.models import Course, CourseVersion
from app.modules.identity.models import Account, Role
from app.modules.students import service
from app.modules.students.models import Category, Registration
from app.modules.students.schemas import StudentRecord

router = APIRouter(prefix="/me/course-options")
StudentActor = Annotated[Account, Depends(require_roles(Role.STUDENT))]


class CourseSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: int = Field(gt=0)
    category: Category
    extra_lessons: int = Field(ge=0, le=100)


def selected_categories(student, registrations):
    setup = student.setup or {}
    if setup.get("both"):
        return list(Category)
    if setup.get("category") in tuple(Category):
        return [Category(setup["category"])]
    return [category for category in Category if category in registrations] or list(Category)


def current_registrations(db, student_id):
    return {row.category: row for row in db.scalars(
        select(Registration).where(Registration.student_id == student_id)
    )}


@router.get("")
def options(db: DatabaseSession, actor: StudentActor):
    student = service.my_profile(db, actor)
    registrations = current_registrations(db, student.id)
    categories = selected_categories(student, registrations)
    latest = select(func.max(CourseVersion.version)).where(
        CourseVersion.course_id == Course.id
    ).correlate(Course).scalar_subquery()
    catalog = db.execute(select(Course, CourseVersion).join(
        CourseVersion, (CourseVersion.course_id == Course.id) & (CourseVersion.version == latest)
    ).where(Course.active).order_by(Course.price, Course.id)).all()
    options_by_category = []
    for category in categories:
        choices = []
        for course, version in catalog:
            if category not in version.vehicle_categories or course.lesson_count <= 0:
                continue
            reasons = courses.evaluate_eligibility(
                db, student_id=student.id, course_id=course.id, vehicle_categories=[category],
            ).reasons if version.prerequisites else []
            choices.append({
                **courses.course_view(course, version),
                "package_price": courses.published_lesson_price(course, version),
                "unavailable_reasons": reasons,
            })
        options_by_category.append({"category": category, "courses": choices})
    return {
        "groups": options_by_category,
        "registrations": service.read_record(db, student).registrations,
        "extra_lesson_price": extra_lesson_price(db),
        "has_learner_licence": bool((student.setup or {}).get("has_learner_licence")),
    }


@router.put("/selection", response_model=StudentRecord)
def choose(data: CourseSelection, db: DatabaseSession, actor: StudentActor):
    student = service.my_profile(db, actor, lock=True)
    registrations = current_registrations(db, student.id)
    if data.category not in selected_categories(student, registrations):
        raise HTTPException(422, "Choose a vehicle category from your learner profile.")
    record = registrations.get(data.category)
    if record is not None and record.status == "approved":
        raise HTTPException(409, "This category is already approved. Ask staff to change your package.")
    course = db.get(Course, data.course_id, with_for_update={"read": True})
    if course is None or not course.active or course.lesson_count <= 0:
        raise HTTPException(404, "This course is unavailable.")
    eligibility = courses.evaluate_eligibility(
        db, student_id=student.id, course_id=course.id, vehicle_categories=[data.category],
    )
    if not eligibility.eligible:
        raise HTTPException(409, "Complete the course prerequisites before requesting this package.")
    if (record and record.status != "rejected" and record.requested_course_id == course.id
            and record.requested_extra_lessons == data.extra_lessons):
        return service.read_record(db, student)
    if record is None:
        record = Registration(student_id=student.id, category=data.category)
        db.add(record)
    record.requested_course_id = course.id
    record.requested_extra_lessons = data.extra_lessons
    if record.status in (None, "rejected"):
        record.trial_booking_id = None
        service.transition(db, record, actor, "submitted")
    record_change(db, actor.id, "registration.course_requested", "registration", record.id)
    db.commit()
    return service.read_record(db, student)
