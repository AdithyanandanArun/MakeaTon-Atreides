"""Build the dashboard from the same records used for booking and licensing."""
from datetime import UTC, datetime

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.modules.billing.models import CreditLot, Invoice, Payment
from app.modules.billing.service import _is_unexpired
from app.modules.courses.models import Course
from app.modules.dashboard.models import StudentLifecycleSnapshot
from app.modules.documents.service import APPLICATION_PROOFS, current_documents, effective_status
from app.modules.identity.models import OperationsAccount
from app.modules.instructors.models import Allocation
from app.modules.licensing.models import Application, IssuedLicence, TestAttempt
from app.modules.licensing.service import practical_eligibility
from app.modules.routes.models import Route
from app.modules.scheduling.models import Booking
from app.modules.students.models import Registration, Student


def instructor_students(db: Session, instructor_id: int) -> set[str]:
    assigned = select(Allocation.student_id).where(Allocation.instructor_id == instructor_id)
    scheduled = select(Booking.student_id).where(
        Booking.instructor_id == instructor_id, Booking.student_id.is_not(None),
        Booking.status.in_(["confirmed", "attended", "completed"]),
    )
    return {str(value) for value in db.scalars(assigned.union(scheduled))}


def _credits(db: Session, student_id: int, category: str) -> dict:
    lots = db.scalars(select(CreditLot).filter_by(student_id=student_id, category=category)).all()
    scope = (Invoice.student_id == student_id, Invoice.category == category)
    billed = db.scalar(select(func.sum(Invoice.total_amount)).where(*scope)) or 0
    collected, refunded = db.execute(select(
        func.sum(case((Payment.kind == "payment", Payment.amount), else_=0)),
        func.sum(case((Payment.kind == "refund", Payment.amount), else_=0)),
    ).join(Invoice).where(*scope)).one()
    return dict(
        total_credits=sum(row.original_credits for row in lots),
        used_credits=sum(row.used_credits for row in lots),
        remaining_credits=sum(row.available_credits for row in lots if _is_unexpired(row.expires_at)),
        amount_paid=(collected or 0) - (refunded or 0),
        amount_due=max(0, billed - (collected or 0)),
    )


def student_snapshot(db: Session, student_id: str, category=None) -> StudentLifecycleSnapshot | None:
    # External lifecycle imports have opaque IDs. Local IDs always use live data.
    if not student_id.isdecimal() or len(student_id) > 10 or int(student_id) > 2147483647:
        return db.get(StudentLifecycleSnapshot, student_id)
    sid = int(student_id)
    if not db.get(Student, sid):
        return None
    query = select(Registration).filter_by(student_id=sid)
    if category:
        query = query.filter_by(category=category)
    reg = db.scalar(query.order_by(Registration.category, Registration.id))
    category = reg.category if reg else category or "four_wheeler"
    course = db.get(Course, reg.course_id) if reg and reg.course_id else None
    docs = current_documents(db, sid)
    proofs = {kind: effective_status(docs[kind]) if kind in docs else "missing" for kind in APPLICATION_PROOFS}
    pending = [kind for kind, state in proofs.items() if state != "verified"]
    doc_status = next((state for state in ("rejected", "missing") if state in proofs.values()),
                      "pending_review" if pending else "verified")
    scope = dict(student_id=sid, category=category)
    now = datetime.now(UTC)
    bookings = select(Booking).filter_by(**scope)
    lesson = db.scalar(bookings.where(
        Booking.status == "confirmed", Booking.start_at >= now, Booking.kind.in_(["practical", "trial"]),
    ).order_by(Booking.start_at).limit(1))
    allocation = db.get(Allocation, sid)
    coach_id = lesson.instructor_id if lesson else allocation.instructor_id if allocation else None
    coach = db.get(OperationsAccount, coach_id) if coach_id else None
    route = db.get(Route, lesson.route_id) if lesson and lesson.route_id else None
    completed = db.scalar(select(func.count()).select_from(Booking).filter_by(
        **scope, kind="practical", status="completed",
    ))
    result = StudentLifecycleSnapshot(
        student_id=student_id, student_name=db.get(OperationsAccount, sid).name,
        vehicle_category=category, documents_status=doc_status, pending_documents=pending,
        registration_status=({"approved": "enrolled", "rejected": "rejected"}.get(
            reg.status, "pending_approval") if reg else "new"),
        learners_licence_status="not_started", learners_licence_attempts=0,
        driving_test_status="not_started", driving_test_attempts=0, licence_issued=False,
        practical_lessons_completed=completed, practical_lessons_required=course.lesson_count if course else 15,
        assigned_instructor_id=str(coach_id) if coach_id else None,
        assigned_instructor_name=coach.name if coach else None,
        next_booking=dict(
            booking_id=str(lesson.id), scheduled_at=lesson.start_at, vehicle_category=category,
            instructor_id=str(coach_id) if coach else None, instructor_name=coach.name if coach else None,
            route_name=route.name if route else None, pickup_point=lesson.pickup, dropoff_point=lesson.dropoff,
        ) if lesson else None,
        credits_summary=_credits(db, sid, category), upcoming_appointments=[],
    )
    for app in db.scalars(select(Application).filter_by(**scope).where(Application.status != "expired")):
        attempts = db.scalars(select(TestAttempt).filter_by(application_id=app.id)
                              .where(TestAttempt.outcome.is_distinct_from("cancelled")).order_by(TestAttempt.number.desc())).all()
        last = attempts[0] if attempts else None
        issued = db.get(IssuedLicence, app.id)
        if app.kind == "learner":
            result.learners_licence_attempts = len(attempts)
            result.learners_licence_status = {"scheduled": "appointment_booked",
                                              "failed": "failed"}.get(app.status, "applied")
            if issued and practical_eligibility(db, sid, category).eligible:
                result.learners_licence_status = "verified"
                result.learners_licence_number = issued.number
        else:
            result.driving_test_attempts = len(attempts)
            result.driving_test_last_result = last.outcome if last else None
            result.driving_test_status = {"prepared": "preparing", "submitted": "applied",
                                          "issued": "passed"}.get(app.status, app.status)
            if issued:
                result.licence_issued = True
                result.licence_number = issued.number
        if last and not last.outcome and last.starts_at >= now:
            result.upcoming_appointments.append(dict(
                appointment_type="learners_licence" if app.kind == "learner" else "driving_test",
                scheduled_at=last.starts_at, location=last.location, reference_number=app.external_reference,
            ))
    return result
