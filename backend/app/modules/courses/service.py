"""Publish immutable course terms and purchase enrolments against a version."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.courses.models import Course, CourseEnrolment, CourseVersion
from app.modules.courses.schemas import (
    CourseDefinition,
    CourseEligibility,
    CourseEnrolmentCreate,
    CourseEnrolmentRead,
    CourseVersionRead,
    RequirementResult,
)
from app.modules.documents import service as documents
from app.modules.documents.models import DocumentKind
from app.modules.licensing.models import Application, IssuedLicence, LicenceKind
from app.modules.licensing.service import practical_eligibility
from app.modules.students.models import Registration, Student

DEFAULT_CATEGORIES = {
    "two_wheeler": ["two_wheeler"],
    "four_wheeler": ["four_wheeler"],
    "combined": ["two_wheeler", "four_wheeler"],
}


def current_version(db: Session, course_id: int) -> CourseVersion | None:
    return db.scalar(
        select(CourseVersion)
        .where(CourseVersion.course_id == course_id)
        .order_by(CourseVersion.version.desc())
        .limit(1)
    )


def read_version(version: CourseVersion | None) -> dict | None:
    if version is None:
        return None
    return CourseVersionRead.model_validate(version).model_dump(mode="json")


def course_view(course: Course, version: CourseVersion | None) -> dict:
    return {
        "id": course.id,
        "name": course.name,
        "category": course.category,
        "price": course.price,
        "duration_days": course.duration_days,
        "lesson_count": course.lesson_count,
        "curriculum": course.curriculum,
        "requirements": course.requirements,
        "additional": course.additional,
        "active": course.active,
        "current_version": read_version(version),
    }


def published_lesson_price(course: Course, version: CourseVersion | None):
    """Return the school fee for the advertised number of practical lessons."""
    if version and version.pricing_unit == "per_lesson":
        return course.price * course.lesson_count
    return course.price


def _definition_categories(data: CourseDefinition) -> list[str]:
    return list(data.vehicle_categories or DEFAULT_CATEGORIES[data.category])


def _lesson_types(data: CourseDefinition) -> list[dict]:
    if data.lesson_types is not None:
        lessons = [lesson.model_dump() for lesson in data.lesson_types]
    else:
        duration = 30 if data.category == "two_wheeler" else 45
        lessons = ([{
            "type": "practical",
            "count": data.lesson_count,
            "duration_minutes": duration,
            "vehicle_category": None,
        }] if data.lesson_count else [])
    return lessons


def save_course(
    db: Session, data: CourseDefinition, *, actor_id: int, course_id: int | None = None
) -> Course:
    """Create a catalogue entry or publish a new, non-destructive version."""
    course = db.get(Course, course_id, with_for_update=True) if course_id is not None else None
    if course_id is not None and course is None:
        raise HTTPException(404, "Unknown course.")
    if course is None:
        course = Course()

    course.name = data.name
    course.category = data.category
    course.price = data.price
    course.duration_days = data.duration_days
    course.lesson_count = data.lesson_count
    course.curriculum = data.curriculum
    course.requirements = data.requirements
    course.additional = data.additional
    course.active = data.active
    db.add(course)
    db.flush()

    previous = current_version(db, course.id)
    version = CourseVersion(
        course_id=course.id,
        version=(previous.version + 1 if previous else 1),
        name=data.name,
        category=data.category,
        price=data.price,
        pricing_unit=data.pricing_unit,
        duration_days=data.duration_days,
        lesson_count=data.lesson_count,
        vehicle_categories=_definition_categories(data),
        lesson_types=_lesson_types(data),
        included_services=[item for item in data.included_services],
        theory_components=[item for item in data.theory_components],
        simulator_sessions=data.simulator_sessions,
        prerequisites=list(data.prerequisites),
        curriculum_items=[item.model_dump() for item in data.curriculum_items],
        curriculum=data.curriculum,
        requirements=data.requirements,
        created_by_id=actor_id,
    )
    db.add(version)
    db.commit()
    db.refresh(course)
    return course


def list_versions(db: Session, course_id: int) -> list[CourseVersionRead]:
    if db.get(Course, course_id) is None:
        raise HTTPException(404, "Unknown course.")
    rows = db.scalars(
        select(CourseVersion)
        .where(CourseVersion.course_id == course_id)
        .order_by(CourseVersion.version.desc())
    ).all()
    return [CourseVersionRead.model_validate(row) for row in rows]


def _approved_registration(db: Session, student_id: int, category: str) -> bool:
    return db.scalar(
        select(Registration.id).where(
            Registration.student_id == student_id,
            Registration.category == category,
            Registration.status == "approved",
        )
    ) is not None


def _valid_driving_licence(db: Session, student_id: int, category: str) -> bool:
    day = datetime.now(UTC).date()
    issued = db.scalar(
        select(IssuedLicence)
        .join(Application, Application.id == IssuedLicence.application_id)
        .where(
            Application.student_id == student_id,
            Application.category == category,
            Application.kind == LicenceKind.DRIVING,
            Application.status == "issued",
            IssuedLicence.valid_from <= day,
            IssuedLicence.valid_until >= day,
        )
    )
    if issued is None:
        return False
    document = documents.verified_documents(db, student_id).get(DocumentKind.DRIVING_LICENCE)
    return document is not None and document.id == issued.document_id


def evaluate_eligibility(
    db: Session,
    *,
    student_id: int,
    course_id: int,
    vehicle_categories: list[str] | None = None,
) -> CourseEligibility:
    student = db.get(Student, student_id)
    if student is None:
        raise HTTPException(404, "Student not found.")
    course = db.get(Course, course_id)
    if course is None:
        raise HTTPException(404, "Unknown course.")
    version = current_version(db, course_id)
    if version is None:
        raise HTTPException(409, "This course has no published version.")
    selected_categories = list(vehicle_categories or version.vehicle_categories)
    if (
        not selected_categories
        or len(set(selected_categories)) != len(selected_categories)
        or not set(selected_categories) <= set(version.vehicle_categories)
    ):
        raise HTTPException(422, "Choose vehicle categories included in this course version.")

    checks: list[RequirementResult] = []
    for category in selected_categories:
        for prerequisite in version.prerequisites:
            if prerequisite == "approved_registration":
                passed = _approved_registration(db, student_id, category)
                message = "Approved registration exists." if passed else f"Approved {category.replace('_', ' ')} registration is required."
            elif prerequisite == "valid_learner_licence":
                result = practical_eligibility(db, student_id, category)
                passed = result.eligible
                message = "A verified, valid learner licence exists." if passed else (result.reason or "A valid learner licence is required.")
            elif prerequisite == "valid_driving_licence":
                passed = _valid_driving_licence(db, student_id, category)
                message = "A verified, valid driving licence exists." if passed else f"A verified, valid {category.replace('_', ' ')} driving licence is required."
            else:  # Keep stored data fail-closed if a later version adds a rule.
                passed = False
                message = f"Unsupported course prerequisite: {prerequisite}."
            checks.append(RequirementResult(
                key=prerequisite,
                vehicle_category=category,
                satisfied=passed,
                message=message,
            ))
    reasons = [item.message for item in checks if not item.satisfied]
    return CourseEligibility(
        course_id=course_id,
        student_id=student_id,
        eligible=not reasons,
        requirements=checks,
        reasons=reasons,
    )


def _credit_totals(version: CourseVersion, vehicle_categories: list[str]) -> dict[str, int]:
    totals: dict[str, int] = {}
    categories = set(vehicle_categories)
    for lesson in version.lesson_types:
        lesson_type = lesson["type"]
        category = lesson.get("vehicle_category")
        if lesson_type == "practical":
            selected = [category] if category else vehicle_categories
            for item in selected:
                if item in categories:
                    key = f"{item}:practical"
                    totals[key] = totals.get(key, 0) + int(lesson["count"])
        else:
            totals[lesson_type] = totals.get(lesson_type, 0) + int(lesson["count"])
    if version.simulator_sessions:
        totals["simulator"] = max(totals.get("simulator", 0), version.simulator_sessions)
    return totals


def _purchased_terms(version: CourseVersion, vehicle_categories: list[str]) -> dict:
    return {
        "course_name": version.name,
        "course_version": version.version,
        "category": version.category,
        "price": str(version.price),
        "pricing_unit": version.pricing_unit,
        "duration_days": version.duration_days,
        "lesson_count": version.lesson_count,
        "vehicle_categories": list(vehicle_categories),
        "lesson_types": [dict(item) for item in version.lesson_types],
        "included_services": list(version.included_services),
        "theory_components": list(version.theory_components),
        "simulator_sessions": version.simulator_sessions,
        "prerequisites": list(version.prerequisites),
        "curriculum_items": [dict(item) for item in version.curriculum_items],
        "curriculum": version.curriculum,
        "requirements": version.requirements,
    }


def purchase_enrolment(
    db: Session, data: CourseEnrolmentCreate, *, actor_id: int
) -> CourseEnrolmentRead:
    if db.get(Student, data.student_id) is None:
        raise HTTPException(404, "Student not found.")
    course = db.get(Course, data.course_id, with_for_update={"read": True})
    if course is None:
        raise HTTPException(404, "Unknown course.")
    if not course.active:
        raise HTTPException(409, "This course is no longer available for purchase.")
    version = current_version(db, course.id)
    if version is None:
        raise HTTPException(409, "This course has no published version.")
    selected_categories = list(data.vehicle_categories or version.vehicle_categories)

    eligibility = evaluate_eligibility(
        db,
        student_id=data.student_id,
        course_id=course.id,
        vehicle_categories=selected_categories,
    )
    if not eligibility.eligible:
        raise HTTPException(409, {
            "message": "The learner does not meet this course's prerequisites.",
            "reasons": eligibility.reasons,
        })

    totals = _credit_totals(version, selected_categories)
    purchase_price = version.price
    if version.pricing_unit == "per_lesson":
        practical = sum(count for key, count in totals.items() if key.endswith(":practical"))
        if not practical:
            raise HTTPException(422, "A per-lesson enrolment needs at least one practical lesson.")
        purchase_price *= practical
        if purchase_price >= 10 ** 10:
            raise HTTPException(422, "Enrolment total exceeds the supported amount.")
    enrolment = CourseEnrolment(
        student_id=data.student_id,
        course_id=course.id,
        course_version_id=version.id,
        vehicle_categories=selected_categories,
        purchased_price=purchase_price,
        purchased_terms=_purchased_terms(version, selected_categories),
        credits_total=totals,
        credits_remaining=dict(totals),
        status="active",
        created_by_id=actor_id,
    )
    db.add(enrolment)
    db.commit()
    db.refresh(enrolment)
    return CourseEnrolmentRead.model_validate(enrolment)


def list_enrolments(
    db: Session, *, student_id: int | None, limit: int, offset: int
) -> list[CourseEnrolmentRead]:
    query = select(CourseEnrolment)
    if student_id is not None:
        query = query.where(CourseEnrolment.student_id == student_id)
    rows = db.scalars(
        query.order_by(CourseEnrolment.purchased_at.desc(), CourseEnrolment.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return [CourseEnrolmentRead.model_validate(row) for row in rows]


def get_enrolment(db: Session, enrolment_id: int) -> CourseEnrolmentRead:
    enrolment = db.get(CourseEnrolment, enrolment_id)
    if enrolment is None:
        raise HTTPException(404, "Course enrolment not found.")
    return CourseEnrolmentRead.model_validate(enrolment)
