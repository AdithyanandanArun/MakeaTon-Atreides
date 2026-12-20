from datetime import datetime, timedelta, UTC
from collections import Counter
from sqlalchemy import select, func, exists
from fastapi import APIRouter, Depends
from pydantic import BaseModel
from app.modules.documents.models import Document
from app.modules.licensing.models import Application
from app.api.dependencies import DatabaseSession, OperationsUser, require_roles, staff
from app.modules.billing.models import BillingSettings, Invoice
from app.modules.billing.service import summary
from app.modules.courses.models import Course
from app.modules.enquiries.models import Enquiry
from app.modules.fleet.models import Vehicle
from app.modules.fleet.service import eligible_vehicle
from app.modules.instructors.models import Instructor
from app.modules.instructors.service import SCHOOL, InstructorCalendar
from app.modules.routes.models import Route
from app.modules.scheduling.models import Booking
from app.modules.scheduling.policy import SchoolPolicy
from app.modules.scheduling.service import booking_views
from app.modules.students.models import Student
from app.modules.identity.models import Account as LoginAccount, Role
from app.modules.identity.models import OperationsAccount as Account

router = APIRouter()


class SchoolSetupStatus(BaseModel):
    school_policy: bool
    billing_settings: bool
    course: bool
    instructor_account: bool
    instructor_profile: bool
    vehicle: bool
    route: bool
    has_school_activity: bool


@router.get(
    "/dashboard/school-setup",
    response_model=SchoolSetupStatus,
    dependencies=[Depends(require_roles(Role.ADMINISTRATOR))],
)
def school_setup_status(db: DatabaseSession) -> SchoolSetupStatus:
    """Read saved setup directly, including progress made before onboarding existed."""
    active_instructors = (
        select(LoginAccount.operations_id)
        .join(Account, Account.id == LoginAccount.operations_id)
        .where(LoginAccount.active, LoginAccount.role == Role.INSTRUCTOR,
               Account.active, Account.role == Role.INSTRUCTOR.value)
    )
    status = db.execute(select(
        exists().where(SchoolPolicy.id == 1).label("school_policy"),
        exists().where(BillingSettings.id == 1).label("billing_settings"),
        exists().where(Course.active).label("course"),
        active_instructors.exists().label("instructor_account"),
        exists().where(Instructor.active, Instructor.id.in_(active_instructors)).label("instructor_profile"),
        exists().where(Vehicle.active).label("vehicle"),
        exists().where(Route.active).label("route"),
        (exists().where(Booking.student_id.is_not(None)) | exists().where(Invoice.id.is_not(None)))
        .label("has_school_activity"),
    )).mappings().one()
    return SchoolSetupStatus.model_validate(status)


@router.get("/dashboard")
def dashboard(db: DatabaseSession, user: OperationsUser):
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
    upcoming = db.scalars(
        select(Booking)
        .where(Booking.status == "confirmed", Booking.start_at >= now)
        .order_by(Booking.start_at, Booking.id)
        .limit(6)
    ).all()
    busy_teachers, busy_vehicles = set(), set()
    seconds = Counter()
    for booking in bookings:
        begin = booking.start_at
        finish = booking.end_at
        if begin.tzinfo is None:
            begin = begin.replace(tzinfo=UTC)
            finish = finish.replace(tzinfo=UTC)
        if begin <= now < finish and booking.status in ("confirmed", "attended"):
            busy_teachers.add(booking.instructor_id)
            busy_vehicles.add(booking.vehicle_id)
        if booking.kind != "maintenance" and booking.status != "no_show":
            seconds[booking.vehicle_id] += (min(finish, end) - max(begin, start)).total_seconds()
    until = now + timedelta(minutes=1)
    calendar = InstructorCalendar(db, now, until)
    free = sum(
        teacher.id not in busy_teachers
        and any(calendar.eligible(teacher.id, c, now, until) for c in teacher.categories)
        for teacher in calendar.instructors.values()
    )
    vehicles = db.execute(
        select(Vehicle.id, Vehicle.plate, eligible_vehicle(until).label("eligible"))
        .where(Vehicle.active)
    ).all()
    reviews = select(Document.student_id).where(Document.status == "pending")
    applications = select(Application.student_id).where(
        Application.status.not_in(("issued", "expired"))
    )
    reviewing = Student.id.in_(reviews)
    applying = Student.id.in_(applications)
    total, pending, review_count, application_count = db.execute(
        select(
            func.count(Student.id),
            func.count().filter(Student.enrolled_at.is_(None)),
            func.count().filter(reviewing),
            func.count().filter(applying),
        )
    ).one()
    # Keep names for today's timetable as well as the most recent admissions.
    recent = select(Student.id).order_by(Student.id.desc()).limit(50)
    students = db.execute(
        select(Student.id, Account.name, reviewing, applying)
        .join(Account, Account.id == Student.id)
        .where(Student.id.in_(recent) | Student.id.in_([b.student_id for b in bookings]))
        .order_by(Student.id.desc())
    ).all()
    callbacks = db.scalar(
        select(func.count())
        .select_from(Enquiry)
        .where(Enquiry.status == "open", Enquiry.follow_up_at <= now)
    )
    stats = dict(
        students=total,
        today_bookings=len(bookings),
        available_instructors=free,
        available_vehicles=sum(
            v.eligible and v.id not in busy_vehicles for v in vehicles
        ),
        trials=sum(b.kind == "trial" for b in bookings),
        tests=sum(b.kind == "test" for b in bookings),
        pending_registrations=pending,
        document_reviews=review_count,
        licence_applications=application_count,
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
        upcoming=booking_views(db, upcoming),
        workload=workload,
        vehicle_hours={
            v.plate: round(seconds[v.id] / 3600, 2) for v in vehicles
        },
        students=[
            dict(id=sid, name=name, review_pending=review, application_pending=application)
            for sid, name, review, application in students
        ],
    )


@router.get("/lessons/{booking_id}/record")
def lesson_record(booking_id: int, db: DatabaseSession, user: OperationsUser):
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
