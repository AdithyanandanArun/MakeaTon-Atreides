"""Eight-stage timeline derived from authoritative student records."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.courses.models import Course
from app.modules.dashboard.models import StudentLifecycleSnapshot
from app.modules.documents.models import DocumentReview
from app.modules.documents.service import (
    APPLICATION_PROOFS,
    current_documents,
    effective_status,
)
from app.modules.enquiries.models import Enquiry
from app.modules.licensing.models import Application, IssuedLicence, TestAttempt
from app.modules.scheduling.models import Booking
from app.modules.students.models import EnrolmentSignature, Registration, RegistrationEvent, Student


def _utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def build_timeline(db: Session, student_id: str, category: str | None = None) -> dict:
    """Return evidence-based milestones; unknown dates remain null."""
    if (
        not student_id.isdecimal()
        or len(student_id) > 10
        or int(student_id) > 2147483647
    ):
        snapshot = db.get(StudentLifecycleSnapshot, student_id)
        if not snapshot:
            raise HTTPException(404, "Student not found")
        return _imported_timeline(snapshot)
    sid = int(student_id)
    student = db.get(Student, sid)
    if not student:
        raise HTTPException(404, "Student not found")
    query = select(Registration).where(Registration.student_id == sid)
    if category:
        query = query.where(Registration.category == category)
    reg = db.scalar(query.order_by(Registration.category, Registration.id))
    category = category or (reg.category if reg else "four_wheeler")
    enquiry = db.get(Enquiry, reg.enquiry_id) if reg and reg.enquiry_id else None
    trial = db.scalar(
        select(Booking)
        .where(
            Booking.student_id == sid,
            Booking.category == category,
            Booking.kind == "trial",
            Booking.status.in_(["attended", "completed"]),
        )
        .order_by(Booking.start_at.desc())
    )
    direct = bool(
        reg and reg.status == "approved" and not reg.trial_booking_id and not trial
    )
    docs = current_documents(db, sid)
    signature = db.scalar(
        select(EnrolmentSignature)
        .where(EnrolmentSignature.student_id == sid)
        .order_by(EnrolmentSignature.signed_at.desc())
        .limit(1)
    )
    verified = all(
        kind in docs and effective_status(docs[kind]) == "verified"
        for kind in APPLICATION_PROOFS
    )
    doc_date = None
    if verified and signature:
        reviews = [
            db.scalar(
                select(DocumentReview)
                .where(
                    DocumentReview.document_id == docs[kind].id,
                    DocumentReview.status == "verified",
                )
                .order_by(DocumentReview.id.desc())
                .limit(1)
            )
            for kind in APPLICATION_PROOFS
        ]
        if all(reviews):
            doc_date = max(
                [signature.signed_at] + [review.reviewed_at for review in reviews],
                key=_utc,
            )
    apps = {
        app.kind: app
        for app in db.scalars(
            select(Application).where(
                Application.student_id == sid,
                Application.category == category,
                Application.status != "expired",
            )
        )
    }
    learner = apps.get("learner")
    driving = apps.get("driving")
    ll = db.get(IssuedLicence, learner.id) if learner else None
    dl = db.get(IssuedLicence, driving.id) if driving else None
    attempts = (
        db.scalars(
            select(TestAttempt).where(
                TestAttempt.application_id.in_([a.id for a in apps.values()]),
                TestAttempt.outcome.is_distinct_from("cancelled"),
            )
        ).all()
        if apps
        else []
    )
    passed = next(
        (
            a
            for a in sorted(attempts, key=lambda a: _utc(a.starts_at), reverse=True)
            if driving and a.application_id == driving.id and a.outcome == "passed"
        ),
        None,
    )
    lessons = db.scalars(
        select(Booking)
        .where(
            Booking.student_id == sid,
            Booking.category == category,
            Booking.kind == "practical",
            Booking.status == "completed",
        )
        .order_by(Booking.start_at)
    ).all()
    course = db.get(Course, reg.course_id) if reg and reg.course_id else None
    required = course.lesson_count if course else None
    practical_done = bool(required and len(lessons) >= required)
    registration_date = db.scalar(
        select(RegistrationEvent.occurred_at).where(
            RegistrationEvent.registration_id == reg.id,
            RegistrationEvent.status.in_(("submitted", "approved")),
        ).order_by(RegistrationEvent.occurred_at).limit(1)
    ) if reg else None
    records = [
        (
            "enquiry",
            "Enquiry",
            bool(enquiry),
            enquiry.created_at if enquiry else None,
            "Enquiry recorded" if enquiry else "No linked enquiry recorded",
            "/enrolment",
            False,
        ),
        (
            "trial_direct",
            "Trial or direct enrolment",
            bool(trial or direct),
            trial.start_at if trial else student.enrolled_at if direct else None,
            "Trial completed"
            if trial
            else "Direct enrolment"
            if direct
            else "Complete a trial or enrol directly",
            "/enrolment",
            bool(reg and reg.status == "rejected"),
        ),
        (
            "registration", "Registration", bool(reg and reg.status in ("submitted", "approved")),
            registration_date,
            f"Registration {reg.status.replace('_', ' ')}" if reg else "Submit your registration",
            "/enrolment", bool(reg and reg.status == "rejected"),
        ),
        (
            "documents",
            "Verified documents and signature",
            bool(verified and signature),
            doc_date,
            "Identity and address verified; declaration signed"
            if verified and signature
            else "Verify identity and address and sign the declaration",
            "/documents",
            any(
                effective_status(docs[k]) in ("rejected", "expired")
                for k in APPLICATION_PROOFS
                if k in docs
            ),
        ),
        (
            "learner_licence",
            "Learner licence",
            bool(ll),
            ll.valid_from if ll else None,
            "Learner licence recorded"
            if ll
            else "Obtain and verify your learner licence",
            "/licensing",
            bool(learner and learner.status == "failed"),
        ),
        (
            "practical",
            "Practical training",
            practical_done,
            lessons[required - 1].start_at if practical_done else None,
            f"{len(lessons)} of {required} lessons completed"
            if required
            else f"{len(lessons)} lessons completed; course requirement unavailable",
            "/operations?page=scheduling",
            False,
        ),
        (
            "driving_test",
            "Driving test",
            bool(passed),
            passed.starts_at if passed else None,
            "Driving test passed" if passed else "Complete your driving test",
            "/licensing",
            bool(driving and driving.status == "failed"),
        ),
        (
            "licence_issued",
            "Licence issued",
            bool(dl),
            dl.valid_from if dl else None,
            "Driving licence issued" if dl else "Awaiting licence issuance",
            "/licensing",
            False,
        ),
    ]
    appointments = []
    now = datetime.now(UTC)
    for booking in db.scalars(
        select(Booking).where(
            Booking.student_id == sid,
            Booking.category == category,
            Booking.status == "confirmed",
            Booking.kind.in_(["trial", "practical", "test"]),
            Booking.start_at >= now,
        )
    ):
        appointments.append(
            {
                "label": booking.kind.replace("_", " ").title(),
                "scheduled_at": _utc(booking.start_at),
                "location": None,
                "href": "/operations?page=scheduling",
            }
        )
    for attempt in attempts:
        if attempt.outcome is None and _utc(attempt.starts_at) >= now:
            app = next(a for a in apps.values() if a.id == attempt.application_id)
            appointments.append(
                {
                    "label": "Learner licence test"
                    if app.kind == "learner"
                    else "Driving test",
                    "scheduled_at": _utc(attempt.starts_at),
                    "location": attempt.location,
                    "href": "/licensing",
                }
            )
    appointments.sort(key=lambda a: _utc(a["scheduled_at"]))
    return _assemble(
        student_id, category, records, appointments[0] if appointments else None
    )


def _assemble(student_id, category, records, appointment):
    first = next((i for i, row in enumerate(records) if not row[2]), None)
    stages = []
    for i, (key, label, done, date, summary, href, blocked) in enumerate(records):
        state = (
            "completed"
            if done
            else "blocked"
            if blocked
            else "current"
            if i == first
            else "upcoming"
        )
        if isinstance(date, datetime):
            date = _utc(date)
        stages.append(
            {
                "key": key,
                "label": label,
                "status": state,
                "date": date,
                "date_label": (
                    "Valid from"
                    if key in {"learner_licence", "licence_issued"}
                    and not isinstance(date, datetime)
                    else "Date"
                ),
                "summary": summary,
                "href": href,
            }
        )
    return {
        "student_id": student_id,
        "vehicle_category": category,
        "stages": stages,
        "next_appointment": appointment,
    }


def _imported_timeline(snapshot):
    # Imported snapshots do not contain enquiry, trial or signature evidence.
    records = [
        (
            "enquiry",
            "Enquiry",
            False,
            None,
            "No linked enquiry recorded",
            "/enrolment",
            False,
        ),
        (
            "trial_direct",
            "Trial or direct enrolment",
            False,
            None,
            "Trial or direct enrolment not recorded",
            "/enrolment",
            False,
        ),
        (
            "registration", "Registration", False, None,
            "Registration evidence unavailable", "/enrolment", False,
        ),
        (
            "documents",
            "Verified documents and signature",
            False,
            None,
            "Signature evidence unavailable",
            "/documents",
            False,
        ),
        (
            "learner_licence",
            "Learner licence",
            snapshot.learners_licence_status == "verified",
            None,
            "Learner licence status: "
            + snapshot.learners_licence_status.replace("_", " "),
            "/licensing",
            snapshot.learners_licence_status == "failed",
        ),
        (
            "practical",
            "Practical training",
            snapshot.practical_lessons_completed >= snapshot.practical_lessons_required,
            None,
            f"{snapshot.practical_lessons_completed} of {snapshot.practical_lessons_required} lessons completed",
            "/operations?page=scheduling",
            False,
        ),
        (
            "driving_test",
            "Driving test",
            snapshot.driving_test_status == "passed",
            None,
            "Driving test status: " + snapshot.driving_test_status.replace("_", " "),
            "/licensing",
            snapshot.driving_test_status == "failed",
        ),
        (
            "licence_issued",
            "Licence issued",
            snapshot.licence_issued,
            snapshot.licence_issued_at,
            "Driving licence issued"
            if snapshot.licence_issued
            else "Awaiting licence issuance",
            "/licensing",
            False,
        ),
    ]
    appointments = []
    for item in snapshot.upcoming_appointments or []:
        if item.get("scheduled_at") and item.get("status", "scheduled") == "scheduled":
            dt = datetime.fromisoformat(str(item["scheduled_at"]))
            if _utc(dt) >= datetime.now(UTC):
                appointments.append(
                    {
                        "label": item["appointment_type"].replace("_", " ").title(),
                        "scheduled_at": dt,
                        "location": item.get("location"),
                        "href": "/licensing",
                    }
                )
    if (
        snapshot.next_booking
        and snapshot.next_booking.get("scheduled_at")
        and snapshot.next_booking.get("status", "confirmed") == "confirmed"
    ):
        dt = datetime.fromisoformat(str(snapshot.next_booking["scheduled_at"]))
        if _utc(dt) >= datetime.now(UTC):
            appointments.append(
                {
                    "label": "Lesson",
                    "scheduled_at": dt,
                    "location": None,
                    "href": "/operations?page=scheduling",
                }
            )
    appointments.sort(key=lambda a: _utc(a["scheduled_at"]))
    return _assemble(
        snapshot.student_id,
        snapshot.vehicle_category,
        records,
        appointments[0] if appointments else None,
    )
