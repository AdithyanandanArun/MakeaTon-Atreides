from datetime import datetime, timedelta, UTC
from collections import Counter
from sqlalchemy import select, func
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.api.dependencies import DatabaseSession, CurrentUser, staff
from app.modules.billing.service import summary
from app.modules.enquiries.models import Enquiry
from app.modules.fleet.models import Vehicle
from app.modules.instructors.models import Instructor
from app.modules.instructors.service import SCHOOL, eligible
from app.modules.scheduling.models import Booking
from app.modules.students.models import Student
from app.modules.identity.models import Account

router = APIRouter()


class Review(BaseModel):
    practical_eligible: bool
    review_pending: bool
    application_pending: bool


@router.put("/students/{student_id}/review")
def review(student_id: int, data: Review, db: DatabaseSession, user: CurrentUser):
    staff(user, True)
    student = db.get(Student, student_id)
    if not student:
        raise HTTPException(404, "Unknown student")
    if data.practical_eligible and (
        not student.enrolled_at or data.review_pending or data.application_pending
    ):
        raise HTTPException(
            422, "Complete enrolment and pending reviews before granting eligibility."
        )
    for k, v in data.model_dump().items():
        setattr(student, k, v)
    db.commit()
    return student


@router.get("/dashboard")
def dashboard(db: DatabaseSession, user: CurrentUser):
    staff(user)
    now = datetime.now(SCHOOL)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    bookings = db.scalars(
        select(Booking)
        .where(
            Booking.start_at < end,
            Booking.end_at > start,
            Booking.status != "cancelled",
        )
        .order_by(Booking.start_at)
    ).all()
    busy = [
        b
        for b in bookings
        if b.start_at <= now < b.end_at and b.status in ("confirmed", "attended")
    ]
    teachers = db.scalars(select(Instructor).where(Instructor.active)).all()
    vehicles = db.scalars(select(Vehicle).where(Vehicle.active)).all()
    free = sum(
        any(
            eligible(db, t.id, c, now, now + timedelta(minutes=1)) for c in t.categories
        )
        and all(b.instructor_id != t.id for b in busy)
        for t in teachers
    )
    students = db.execute(select(Student, Account.name).join(Account)).all()
    callbacks = db.scalar(
        select(func.count())
        .select_from(Enquiry)
        .where(Enquiry.status == "open", Enquiry.follow_up_at <= now)
    )
    stats = dict(
        students=len(students),
        today_bookings=len(bookings),
        available_instructors=free,
        available_vehicles=sum(
            all(b.vehicle_id != v.id for b in busy) for v in vehicles
        ),
        trials=sum(b.kind == "trial" for b in bookings),
        tests=sum(b.kind == "test" for b in bookings),
        pending_registrations=sum(not s.enrolled_at for s, _ in students),
        document_reviews=sum(s.review_pending for s, _ in students),
        licence_applications=sum(s.application_pending for s, _ in students),
        callbacks_due=callbacks,
    )
    if user.role == "manager":
        stats["today_revenue"] = summary(db, start, end)["revenue"]
        stats["outstanding"] = summary(db, datetime(1970, 1, 1, tzinfo=UTC), end)[
            "outstanding"
        ]
    workload = Counter(b.instructor_id for b in bookings if b.instructor_id)
    return dict(
        stats=stats,
        bookings=bookings,
        workload=workload,
        vehicle_hours={
            v.plate: round(
                sum(
                    (min(b.end_at, end) - max(b.start_at, start)).total_seconds()
                    for b in bookings
                    if b.vehicle_id == v.id
                    and b.kind != "maintenance"
                    and b.status != "no_show"
                )
                / 3600,
                2,
            )
            for v in vehicles
        },
        students=[
            dict(
                id=s.id,
                name=n,
                practical_eligible=s.practical_eligible,
                review_pending=s.review_pending,
                application_pending=s.application_pending,
            )
            for s, n in students
        ],
    )


@router.get("/lessons/{booking_id}/record")
def lesson_record(booking_id: int, db: DatabaseSession, user: CurrentUser):
    """A scoped handoff from a timetable entry to its learning record."""
    from app.modules.scheduling.service import get_visible_booking
    from app.modules.scheduling.models import SchedulingEvent
    from app.modules.routes.models import Route

    b = get_visible_booking(db, booking_id, user)
    history = db.scalars(
        select(SchedulingEvent).filter_by(booking_id=b.id).order_by(SchedulingEvent.id)
    ).all()
    return dict(
        booking=b,
        student=db.get(Account, b.student_id).name if b.student_id else None,
        vehicle=db.get(Vehicle, b.vehicle_id).plate,
        route=db.get(Route, b.route_id) if b.route_id else None,
        history=history,
    )
