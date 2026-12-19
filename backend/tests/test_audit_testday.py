"""Section 27 case 29 on a private PostgreSQL schema."""

from datetime import UTC, datetime, timedelta

from app.modules.assessments.models import DrivingReadinessRecord
from app.modules.courses.models import Course
from app.modules.fleet.models import Vehicle
from app.modules.fleet.operations import incident, reassign
from app.modules.fleet.schemas import IncidentRequest, Reassignment
from app.modules.identity.models import Account, Role
from app.modules.licensing import service
from app.modules.licensing.models import Application, TestAttempt as LicenceTestAttempt
from app.modules.licensing.router import calendar
from app.modules.licensing.schemas import Appointment
from app.modules.scheduling.models import Booking
from app.modules.scheduling.schemas import BookingCreate
from app.modules.scheduling.service import create_booking
from app.modules.students.models import Registration, Student
from sqlalchemy.orm import Session
from test_scheduling import _seed_scheduling_data, isolated_postgres  # noqa: F401
from test_v2_licensing import licence


def test_reassignment_preserves_rto_appointment(isolated_postgres):  # noqa: F811
    with Session(isolated_postgres) as db:
        manager, (student_id,), (coach,), original, route = _seed_scheduling_data(db)
        category = original.category
        actor = Account(email="office@example.test", display_name="Office", operations_id=manager.id,
                        password_hash="unused", role=Role.ADMINISTRATOR)
        spare = Vehicle(category=category, plate="SPARE-29", active=True)
        course = Course(name="Training", category=category, price=1000, duration_days=30,
                        lesson_count=1, curriculum="Driving", requirements="", additional=False, active=True)
        db.add_all([actor, spare, course])
        db.flush()
        start = (datetime.now(UTC) + timedelta(days=3)).replace(hour=4, minute=0, second=0, microsecond=0)
        training = start - timedelta(days=4)
        application = Application(student_id=student_id, category=category, kind="driving", status="submitted")
        db.add_all([
            application,
            Registration(student_id=student_id, category=category, status="approved", course_id=course.id),
            Booking(student_id=student_id, instructor_id=coach, vehicle_id=original.id, category=category,
                    kind="practical", status="completed", start_at=training, end_at=training + timedelta(hours=1)),
            DrivingReadinessRecord(student_id=str(student_id), vehicle_category=category, status="ready_for_test",
                                   recommended_by=str(coach), rationale="Course complete"),
        ])
        proof = licence(db, actor, category=category)
        service.record_existing(db, db.get(Student, student_id), proof, actor)

        historical_booking = Booking(
            student_id=student_id, instructor_id=coach, vehicle_id=original.id, category=category,
            kind="test", status="completed", start_at=training, end_at=training + timedelta(hours=1),
        )
        application.status = "failed"
        db.add(historical_booking)
        db.flush()
        historical_attempt = LicenceTestAttempt(
            application_id=application.id, number=1, starts_at=training, location="Prior RTO",
            booking_id=historical_booking.id, vehicle_id=original.id, instructor_id=coach,
            outcome="failed", failure_reason="Needs more practice",
        )
        db.add(historical_attempt)
        db.commit()

        booking = create_booking(db, manager, BookingCreate(
            student_id=student_id, instructor_id=coach, vehicle_id=original.id, category=category,
            kind="test", start_at=start, end_at=start + timedelta(hours=1),
            route_id=route.id, pickup="School", dropoff="Campus",
        ))
        appointment = Appointment(starts_at=start, location="RTO", booking_id=booking.id)
        service.schedule(db, application, appointment, actor)
        attempt = service.latest_attempt(db, application)
        assert attempt.vehicle_id == original.id
        assert attempt.number == 2
        attempt_id = attempt.id

        fault = incident(IncidentRequest(vehicle_id=original.id, details="Engine failure"), db, manager)
        assert not original.active
        reassign(fault.id, Reassignment(booking_id=booking.id, vehicle_id=spare.id), db, manager)
        db.expire_all()

        reserved = db.get(Booking, booking.id)
        assert (reserved.id, reserved.status, reserved.vehicle_id) == (appointment.booking_id, "confirmed", spare.id)
        assert (reserved.student_id, reserved.instructor_id, reserved.start_at) == (student_id, coach, start)
        assert application.status == "scheduled"
        assert service.latest_attempt(db, application).id == attempt_id
        history, current = service.read_application(db, application).attempts
        assert (history.number, history.outcome, history.failure_reason, history.vehicle_id) == (
            1, "failed", "Needs more practice", original.id,
        )
        (entry,) = calendar(start.date(), start.date(), db, actor, offset=0, limit=10)
        for row in (current, entry):
            assert (row.booking_id, row.starts_at, row.instructor_id) == (reserved.id, start, coach)
        assert (current.vehicle_id, entry.vehicle_id) == (spare.id, spare.id)
