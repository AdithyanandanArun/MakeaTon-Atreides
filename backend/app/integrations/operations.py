"""Consume the shared PostgreSQL operations and assessment records."""

from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import column, func, inspect, select, table
from sqlalchemy.orm import Session

courses = table("courses", column("id"), column("name"), column("category"),
                column("active"), column("additional"), column("lesson_count"))
bookings = table("bookings", column("id"), column("student_id"), column("category"),
                 column("status"), column("kind"), column("start_at"), column("end_at"),
                 column("vehicle_id"), column("instructor_id"))
readiness = table("driving_readiness_records", column("id"), column("student_id"),
                  column("vehicle_category"), column("status"), column("created_at"))


def is_available(db: Session, name: str) -> bool:
    return inspect(db.connection()).has_table(name)


def require_available(db: Session, name: str) -> None:
    if not is_available(db, name):
        raise HTTPException(503, f"The {name.replace('_', ' ')} module is unavailable.")


def matching_courses(db: Session, category: str):
    require_available(db, courses.name)
    return select(courses).where(
        courses.c.active.is_(True), courses.c.additional.is_(False),
        courses.c.category.in_((category, "combined", "both")),
    )


def completed_trial(db: Session, student_id: int, category: str, booking_id: int) -> None:
    require_available(db, bookings.name)
    found = db.scalar(select(bookings.c.id).where(
        bookings.c.id == booking_id, bookings.c.student_id == student_id,
        bookings.c.category == category, bookings.c.kind == "trial",
        bookings.c.status == "completed",
    ))
    if found is None:
        raise HTTPException(409, "Select a completed trial for this student and category.")


def completed_practical_count(db: Session, student_id: int, category: str) -> int:
    require_available(db, bookings.name)
    return db.scalar(select(func.count()).select_from(bookings).where(
        bookings.c.student_id == student_id, bookings.c.category == category,
        bookings.c.kind == "practical", bookings.c.status == "completed",
    )) or 0


def recommended_for_test(db: Session, student_id: int, category: str) -> bool:
    require_available(db, readiness.name)
    status = db.scalar(select(readiness.c.status).where(
        readiness.c.student_id == str(student_id), readiness.c.vehicle_category == category,
    ).order_by(readiness.c.created_at.desc(), readiness.c.id.desc()).limit(1))
    return status == "ready_for_test"


def test_booking(db: Session, booking_id: int, student_id: int, category: str, at: datetime):
    require_available(db, bookings.name)
    booking = db.execute(select(bookings).where(
        bookings.c.id == booking_id, bookings.c.student_id == student_id,
        bookings.c.category == category, bookings.c.kind == "test",
        bookings.c.status.in_(("confirmed", "attended")), bookings.c.start_at <= at,
        bookings.c.end_at > at, bookings.c.instructor_id.is_not(None),
    ).with_for_update()).mappings().one_or_none()
    if booking is None:
        raise HTTPException(409, "Select a matching test reservation with an assigned instructor.")
    return booking
