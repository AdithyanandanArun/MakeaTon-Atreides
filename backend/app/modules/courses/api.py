"""Course catalogue, version history, learner eligibility and purchases."""

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select

from app.api.dependencies import DatabaseSession, OperationsUser, staff
from app.modules.courses import service
from app.modules.courses.models import Course, CourseVersion
from app.modules.courses.schemas import (
    CourseDefinition,
    CourseEligibility,
    CourseEnrolmentCreate,
    CourseEnrolmentRead,
    CourseVersionRead,
    VehicleCategory,
)

router = APIRouter(prefix="/courses", tags=["courses"])


def _can_access_student(user, student_id: int) -> bool:
    return user.role in {"manager", "staff"} or (
        user.role == "student" and user.id == student_id
    )


@router.get("")
def courses(db: DatabaseSession, user: OperationsUser):
    query = select(Course).order_by(Course.id)
    if user.role not in ("manager", "staff"):
        query = query.where(Course.active.is_(True))
    latest = select(func.max(CourseVersion.version)).where(
        CourseVersion.course_id == Course.id
    ).correlate(Course).scalar_subquery()
    query = query.add_columns(CourseVersion).outerjoin(
        CourseVersion, (CourseVersion.course_id == Course.id) & (CourseVersion.version == latest)
    )
    return [service.course_view(row, version) for row, version in db.execute(query)]


@router.post("")
def create_course(data: CourseDefinition, db: DatabaseSession, user: OperationsUser):
    staff(user)
    course = service.save_course(db, data, actor_id=user.id)
    return service.course_view(course, service.current_version(db, course.id))


@router.put("/{course_id}")
def update_course(
    course_id: int, data: CourseDefinition, db: DatabaseSession, user: OperationsUser
):
    staff(user)
    course = service.save_course(db, data, actor_id=user.id, course_id=course_id)
    return service.course_view(course, service.current_version(db, course.id))


@router.get("/{course_id}/versions", response_model=list[CourseVersionRead])
def versions(course_id: int, db: DatabaseSession, user: OperationsUser):
    if db.get(Course, course_id) is None:
        raise HTTPException(404, "Unknown course.")
    return service.list_versions(db, course_id)


@router.get("/{course_id}/eligibility", response_model=CourseEligibility)
def eligibility(
    course_id: int,
    student_id: int,
    db: DatabaseSession,
    user: OperationsUser,
    vehicle_categories: list[VehicleCategory] | None = Query(default=None),
):
    if not _can_access_student(user, student_id):
        raise HTTPException(403, "You may only check eligibility for your own learner profile.")
    return service.evaluate_eligibility(
        db,
        student_id=student_id,
        course_id=course_id,
        vehicle_categories=vehicle_categories,
    )


@router.post(
    "/enrolments", response_model=CourseEnrolmentRead, status_code=status.HTTP_201_CREATED
)
def create_enrolment(
    data: CourseEnrolmentCreate, db: DatabaseSession, user: OperationsUser
):
    if not _can_access_student(user, data.student_id):
        raise HTTPException(403, "You may only purchase an enrolment for your own learner profile.")
    return service.purchase_enrolment(db, data, actor_id=user.id)


@router.get("/enrolments", response_model=list[CourseEnrolmentRead])
def enrolments(
    db: DatabaseSession,
    user: OperationsUser,
    student_id: int | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    if user.role in {"manager", "staff"}:
        resolved_student_id = student_id
    elif user.role == "student":
        if student_id is not None and student_id != user.id:
            raise HTTPException(403, "You may only view your own course enrolments.")
        resolved_student_id = user.id
    else:
        raise HTTPException(403, "You do not have permission to view course enrolments.")
    return service.list_enrolments(
        db, student_id=resolved_student_id, limit=limit, offset=offset
    )


@router.get("/enrolments/{enrolment_id}", response_model=CourseEnrolmentRead)
def enrolment(enrolment_id: int, db: DatabaseSession, user: OperationsUser):
    result = service.get_enrolment(db, enrolment_id)
    if not _can_access_student(user, result.student_id):
        raise HTTPException(403, "You may only view your own course enrolments.")
    return result
