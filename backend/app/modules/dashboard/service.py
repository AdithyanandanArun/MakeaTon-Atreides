"""Assemble the six-stage journey tracker and comprehensive student progress reports."""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.pagination import Pagination
from app.api.learning import AuthenticatedUser, UserRole
from app.modules.assessments import service as assessments_service
from app.modules.assessments.models import LessonAssessment
from app.modules.assessments.schemas import PracticalVehicleCategory
from app.modules.dashboard.live import instructor_students, student_snapshot
from app.modules.scheduling.service import settings_for
from app.modules.scheduling.models import Booking
from app.modules.routes.models import Route
from app.modules.dashboard.models import StudentLifecycleSnapshot
from app.modules.dashboard.schemas import (
    AppointmentSnapshot,
    BookingSnapshot,
    CreditsSnapshot,
    InstructorActionLinks,
    InstructorDashboardRead,
    InstructorHandoverRead,
    InstructorStudentCard,
    JourneyProgressRead,
    JourneyStageItem,
    LessonCountsSummary,
    LifecycleSnapshotRead,
    LifecycleSnapshotUpsert,
    ReadinessIndicators,
    SkillChartPoint,
    StageKey,
    StageStatus,
    StudentDashboardRead,
    StudentProgressReportRead,
    TheoryChartPoint,
    TimetableSlotItem,
)
from app.modules.learning import exam_service, service as learning_service
from app.modules.learning.models import LearningExamAttempt
from app.modules.learning.schemas import AttemptStatus, VehicleCategory
from app.modules.notifications import service as notifications_service


def _utcnow() -> datetime:
    return datetime.now(UTC)


def upsert_lifecycle_snapshot(
    db: Session, student_id: str, payload: LifecycleSnapshotUpsert
) -> LifecycleSnapshotRead:
    snapshot = db.get(StudentLifecycleSnapshot, student_id)
    data = payload.model_dump(mode="json")
    if snapshot is None:
        snapshot = StudentLifecycleSnapshot(student_id=student_id, **data)
        db.add(snapshot)
    else:
        for key, value in data.items():
            setattr(snapshot, key, value)
        snapshot.updated_at = _utcnow()
    db.commit()
    db.refresh(snapshot)
    return LifecycleSnapshotRead.model_validate(snapshot)


def _practical_category_for(raw_category: str, requested: PracticalVehicleCategory | None) -> PracticalVehicleCategory:
    if requested is not None:
        return requested
    if raw_category == VehicleCategory.TWO_WHEELER.value:
        return PracticalVehicleCategory.TWO_WHEELER
    return PracticalVehicleCategory.FOUR_WHEELER


def build_journey_progress(
    db: Session,
    student_id: str,
    *,
    vehicle_category: PracticalVehicleCategory | None = None,
    snapshot: StudentLifecycleSnapshot | None = None,
) -> JourneyProgressRead:
    """Derive the canonical 6-stage journey tracker, handling missing data, new enrolments & repeat attempts."""
    snapshot = snapshot or student_snapshot(db, student_id, vehicle_category)
    has_missing_data = snapshot is None

    raw_cat = snapshot.vehicle_category if snapshot else (vehicle_category.value if vehicle_category else "four_wheeler")
    practical_cat = _practical_category_for(raw_cat, vehicle_category)
    readiness = assessments_service.get_student_readiness(db, student_id, practical_cat)
    theory = exam_service.get_student_theory_progress(db, student_id)

    reg_status = snapshot.registration_status if snapshot else "new"
    doc_status = snapshot.documents_status if snapshot else "missing"
    pending_docs = list(snapshot.pending_documents or []) if snapshot else []
    ll_status = snapshot.learners_licence_status if snapshot else "not_started"
    ll_attempts = snapshot.learners_licence_attempts if snapshot else 0
    dt_status = snapshot.driving_test_status if snapshot else "not_started"
    dt_attempts = snapshot.driving_test_attempts if snapshot else 0
    licence_issued = snapshot.licence_issued if snapshot else False

    lessons_completed = max(
        snapshot.practical_lessons_completed if snapshot else 0,
        readiness.assessed_lessons_count,
    )
    lessons_required = snapshot.practical_lessons_required if snapshot else 15

    # Stage 1: Registration
    s1_actions: list[str] = []
    if reg_status == "enrolled":
        s1_state = StageStatus.COMPLETED
        s1_summary = "Student profile approved and enrolled."
    elif reg_status == "rejected":
        s1_state = StageStatus.ATTENTION_NEEDED
        s1_summary = "Registration requires revision before enrolment."
        s1_actions.append("Review registration rejection reason and resubmit details.")
    elif reg_status == "pending_approval":
        s1_state = StageStatus.CURRENT
        s1_summary = "Registration submitted; awaiting staff approval."
        s1_actions.append("Wait for staff approval of registration application.")
    else:
        s1_state = StageStatus.CURRENT
        s1_summary = "New enrolment profile not finalized yet."
        s1_actions.append("Complete registration details and course selection.")

    # Stage 2: Documents
    s2_actions: list[str] = []
    if doc_status == "verified":
        s2_state = StageStatus.COMPLETED
        s2_summary = "All required identity and address documents verified."
    elif doc_status == "rejected":
        s2_state = StageStatus.ATTENTION_NEEDED
        s2_summary = "One or more documents were rejected and need re-upload."
        if pending_docs:
            s2_actions.append(f"Re-upload rejected documents: {', '.join(pending_docs)}.")
        else:
            s2_actions.append("Re-upload rejected KYC documents.")
    elif doc_status == "pending_review":
        s2_state = StageStatus.CURRENT if s1_state == StageStatus.COMPLETED else StageStatus.UPCOMING
        s2_summary = "Documents uploaded and awaiting staff verification."
        s2_actions.append("Documents are under staff verification.")
    else:
        s2_state = StageStatus.CURRENT if s1_state == StageStatus.COMPLETED else StageStatus.UPCOMING
        s2_summary = "Required documents have not been uploaded yet."
        if pending_docs:
            s2_actions.append(f"Upload pending documents: {', '.join(pending_docs)}.")
        else:
            s2_actions.append("Upload identity, age and address proof documents.")

    # Stage 3: Learner's Licence
    s3_actions: list[str] = []
    ll_repeat = ll_attempts > 1 or (ll_attempts >= 1 and ll_status == "failed")
    if ll_status == "verified":
        s3_state = StageStatus.COMPLETED
        suffix = f" ({ll_attempts} attempts)" if ll_attempts > 1 else ""
        s3_summary = f"Learner's licence verified{suffix}; practical training unlocked."
    elif ll_status == "failed":
        s3_state = StageStatus.ATTENTION_NEEDED
        s3_summary = f"Learner's licence test attempt #{max(ll_attempts, 1)} was unsuccessful."
        s3_actions.append("Practice weak theory topics and schedule a Learner's Licence re-attempt.")
    elif ll_status in {"applied", "appointment_booked"}:
        s3_state = StageStatus.CURRENT if s2_state == StageStatus.COMPLETED else StageStatus.UPCOMING
        s3_summary = (
            "Learner's licence test appointment booked."
            if ll_status == "appointment_booked"
            else "Learner's licence application submitted."
        )
        if not theory.ll_theory_ready:
            s3_actions.append("Pass an LL mock test before your learner's licence appointment.")
    else:
        s3_state = StageStatus.CURRENT if s2_state == StageStatus.COMPLETED else StageStatus.UPCOMING
        s3_summary = "Learner's licence application has not started yet."
        if s2_state == StageStatus.COMPLETED:
            s3_actions.append("Complete mock tests and initiate Learner's Licence application.")

    # Stage 4: Practical Training
    s4_actions: list[str] = []
    practical_done = (
        readiness.is_recommended_for_driving_test
        or dt_status in {"applied", "scheduled", "failed", "passed"}
        or licence_issued
    )
    if practical_done:
        s4_state = StageStatus.COMPLETED
        s4_summary = (
            f"{lessons_completed}/{lessons_required} lessons completed; "
            f"mastery {readiness.overall_mastery_pct}%, driving readiness approved."
        )
    elif s3_state == StageStatus.COMPLETED or lessons_completed > 0:
        s4_state = StageStatus.CURRENT
        s4_summary = (
            f"{lessons_completed}/{lessons_required} lessons completed; "
            f"mastery {readiness.overall_mastery_pct}%."
        )
        if lessons_completed < lessons_required:
            remaining = lessons_required - lessons_completed
            s4_actions.append(f"Complete {remaining} more practical driving lesson(s).")
        if not readiness.is_recommended_for_driving_test:
            s4_actions.append("Obtain instructor driving-test readiness approval.")
    else:
        s4_state = StageStatus.UPCOMING
        s4_summary = "Unlocks once Learner's Licence is verified."

    # Stage 5: Driving Test Application & Attempts
    s5_actions: list[str] = []
    dt_repeat = dt_attempts > 1 or (dt_attempts >= 1 and dt_status == "failed")
    if dt_status == "passed" or licence_issued:
        s5_state = StageStatus.COMPLETED
        suffix = f" on attempt #{dt_attempts}" if dt_attempts > 1 else ""
        s5_summary = f"Driving test passed{suffix}."
    elif dt_status == "failed":
        s5_state = StageStatus.ATTENTION_NEEDED
        s5_summary = f"Driving test attempt #{max(dt_attempts, 1)} unsuccessful; re-attempt required."
        s5_actions.append("Review instructor weaknesses and book a Driving Test re-attempt.")
    elif dt_status in {"preparing", "applied", "scheduled"}:
        s5_state = StageStatus.CURRENT if s4_state == StageStatus.COMPLETED else StageStatus.UPCOMING
        s5_summary = (
            "Driving test appointment scheduled."
            if dt_status == "scheduled"
            else "Driving test application in progress."
        )
        if dt_status != "scheduled":
            s5_actions.append("Confirm driving test slot and assigned test vehicle.")
    else:
        s5_state = StageStatus.CURRENT if s4_state == StageStatus.COMPLETED else StageStatus.UPCOMING
        s5_summary = "Driving test application opens after readiness approval."
        if s4_state == StageStatus.COMPLETED:
            s5_actions.append("Initiate RTO Driving Test application with staff.")

    # Stage 6: Permanent Licence Issuance
    s6_actions: list[str] = []
    if licence_issued:
        s6_state = StageStatus.COMPLETED
        lic_no = f" ({snapshot.licence_number})" if snapshot and snapshot.licence_number else ""
        s6_summary = f"Permanent driving licence issued{lic_no}."
    elif s5_state == StageStatus.COMPLETED:
        s6_state = StageStatus.CURRENT
        s6_summary = "Driving test passed; awaiting final licence issuance."
        s6_actions.append("Track final driving licence dispatch and number confirmation.")
    else:
        s6_state = StageStatus.UPCOMING
        s6_summary = "Final driving licence will be issued after passing the driving test."

    stages = [
        JourneyStageItem(
            key=StageKey.REGISTRATION,
            order=1,
            label="Registration & Enrolment",
            status=s1_state,
            summary=s1_summary,
            pending_actions=s1_actions,
        ),
        JourneyStageItem(
            key=StageKey.DOCUMENTS,
            order=2,
            label="Document Verification",
            status=s2_state,
            summary=s2_summary,
            pending_actions=s2_actions,
        ),
        JourneyStageItem(
            key=StageKey.LEARNERS_LICENCE,
            order=3,
            label="Learner's Licence",
            status=s3_state,
            summary=s3_summary,
            attempt_count=ll_attempts,
            is_repeat_attempt=ll_repeat,
            pending_actions=s3_actions,
        ),
        JourneyStageItem(
            key=StageKey.PRACTICAL_TRAINING,
            order=4,
            label="Practical Training",
            status=s4_state,
            summary=s4_summary,
            pending_actions=s4_actions,
        ),
        JourneyStageItem(
            key=StageKey.DRIVING_TEST,
            order=5,
            label="Driving Test Application",
            status=s5_state,
            summary=s5_summary,
            attempt_count=dt_attempts,
            is_repeat_attempt=dt_repeat,
            pending_actions=s5_actions,
        ),
        JourneyStageItem(
            key=StageKey.LICENCE_ISSUANCE,
            order=6,
            label="Licence Issuance",
            status=s6_state,
            summary=s6_summary,
            pending_actions=s6_actions,
        ),
    ]

    completed_count = sum(1 for s in stages if s.status == StageStatus.COMPLETED)
    overall_pct = round((completed_count / len(stages)) * 100.0, 1)

    current_stage = StageKey.LICENCE_ISSUANCE
    for s in stages:
        if s.status in {StageStatus.ATTENTION_NEEDED, StageStatus.CURRENT}:
            current_stage = s.key
            break
    else:
        if completed_count < len(stages):
            current_stage = stages[completed_count].key

    all_pending = [action for s in stages for action in s.pending_actions]
    is_new_enrolment = (
        completed_count <= 1
        and lessons_completed == 0
        and theory.graded_attempts == 0
        and readiness.assessed_lessons_count == 0
    )

    return JourneyProgressRead(
        student_id=student_id,
        student_name=snapshot.student_name if snapshot else None,
        vehicle_category=VehicleCategory(raw_cat),
        current_stage=current_stage,
        completed_stages_count=completed_count,
        total_stages=6,
        overall_journey_pct=overall_pct,
        is_new_enrolment=is_new_enrolment,
        has_missing_lifecycle_data=has_missing_data,
        stages=stages,
        pending_actions=all_pending,
    )


def build_student_progress_report(
    db: Session,
    student_id: str,
    *,
    vehicle_category: PracticalVehicleCategory | None = None,
    snapshot: StudentLifecycleSnapshot | None = None,
) -> StudentProgressReportRead:
    """Build a complete progress report with charts, lesson counts, history and graceful empty-state notes."""
    snapshot = snapshot or student_snapshot(db, student_id, vehicle_category)
    raw_cat = snapshot.vehicle_category if snapshot else (vehicle_category.value if vehicle_category else "four_wheeler")
    practical_cat = _practical_category_for(raw_cat, vehicle_category)

    journey = build_journey_progress(db, student_id, vehicle_category=practical_cat, snapshot=snapshot)
    learning_summary = learning_service.get_student_learning_summary(db, student_id)
    theory_progress = exam_service.get_student_theory_progress(db, student_id)
    mastery = assessments_service.get_student_mastery(db, student_id, practical_cat)
    readiness = assessments_service.get_student_readiness(db, student_id, practical_cat)
    assessments_page = assessments_service.list_student_assessments(
        db, student_id, Pagination(page=1, page_size=20), vehicle_category=practical_cat
    )

    graded_attempts = db.scalars(
        select(LearningExamAttempt)
        .options(selectinload(LearningExamAttempt.exam))
        .where(
            LearningExamAttempt.student_id == student_id,
            LearningExamAttempt.status != AttemptStatus.IN_PROGRESS.value,
        )
        .order_by(LearningExamAttempt.submitted_at.asc(), LearningExamAttempt.started_at.asc())
        .limit(20)
    ).all()

    theory_chart = [
        TheoryChartPoint(
            attempt_id=a.id,
            exam_title=a.exam.title,
            exam_type=a.exam.exam_type,
            score_pct=a.score_pct,
            passed=a.passed,
            submitted_at=a.submitted_at,
        )
        for a in graded_attempts
    ]

    skill_chart = [
        SkillChartPoint(
            rubric_code=s.rubric_code,
            label=s.rubric_name,
            mastery_pct=s.mastery_pct,
            latest_score=s.latest_score,
            average_score=s.average_score,
            trend=s.trend.value,
            is_weak=s.is_weak,
        )
        for s in mastery.skills
    ]

    completed_lessons = max(
        snapshot.practical_lessons_completed if snapshot else 0,
        mastery.assessed_lessons_count,
    )
    required_lessons = snapshot.practical_lessons_required if snapshot else 15
    lesson_pct = min(100.0, round((completed_lessons / required_lessons) * 100.0, 1)) if required_lessons else 0.0

    notes: list[str] = []
    if snapshot is None:
        notes.append("Lifecycle registration/licensing snapshot has not been synced yet; showing default onboarding state.")
    if learning_summary.total_assigned == 0:
        notes.append("No learning resources are assigned yet.")
    if theory_progress.graded_attempts == 0:
        notes.append("No theory quizzes or mock tests have been completed yet.")
    if mastery.assessed_lessons_count == 0:
        notes.append("No practical lesson assessments have been recorded yet.")

    return StudentProgressReportRead(
        generated_at=_utcnow(),
        student_id=student_id,
        student_name=snapshot.student_name if snapshot else None,
        vehicle_category=practical_cat,
        journey=journey,
        lesson_counts=LessonCountsSummary(
            completed_lessons=completed_lessons,
            required_lessons=required_lessons,
            assessed_lessons=mastery.assessed_lessons_count,
            completion_pct=lesson_pct,
        ),
        readiness=ReadinessIndicators(
            theory_ready=theory_progress.ll_theory_ready,
            mock_test_passed=theory_progress.mock_test_passed,
            practical_mastery_pct=mastery.overall_mastery_pct,
            practical_readiness_status=readiness.readiness_status,
            recommended_for_driving_test=readiness.is_recommended_for_driving_test,
        ),
        learning_summary=learning_summary,
        theory_progress=theory_progress,
        skill_chart=skill_chart,
        theory_chart=theory_chart,
        assessment_history=assessments_page.items,
        data_completeness_notes=notes,
    )


def build_student_dashboard(
    db: Session,
    student_id: str,
    *,
    vehicle_category: PracticalVehicleCategory | None = None,
) -> StudentDashboardRead:
    """Aggregate registration, documents, licence, next booking, credits, progress, mastery, readiness and feedback."""
    snapshot = student_snapshot(db, student_id, vehicle_category)
    report = build_student_progress_report(db, student_id, vehicle_category=vehicle_category, snapshot=snapshot)

    next_lesson = None
    if snapshot and snapshot.next_booking:
        next_lesson = BookingSnapshot.model_validate(snapshot.next_booking)

    credits = (
        CreditsSnapshot.model_validate(snapshot.credits_summary)
        if snapshot and snapshot.credits_summary
        else CreditsSnapshot()
    )

    appointments = [
        AppointmentSnapshot.model_validate(item)
        for item in (snapshot.upcoming_appointments or [])
    ] if snapshot else []

    unread = notifications_service.get_unread_count(db, student_id)

    return StudentDashboardRead(
        school_timezone=settings_for(db)["timezone_name"],
        generated_at=_utcnow(),
        student_id=student_id,
        student_name=snapshot.student_name if snapshot else None,
        vehicle_category=report.vehicle_category,
        registration_status=snapshot.registration_status if snapshot else "new",
        documents_status=snapshot.documents_status if snapshot else "missing",
        pending_documents=list(snapshot.pending_documents or []) if snapshot else [],
        learners_licence_status=snapshot.learners_licence_status if snapshot else "not_started",
        learners_licence_number=snapshot.learners_licence_number if snapshot else None,
        learners_licence_attempts=snapshot.learners_licence_attempts if snapshot else 0,
        driving_test_status=snapshot.driving_test_status if snapshot else "not_started",
        driving_test_attempts=snapshot.driving_test_attempts if snapshot else 0,
        driving_test_last_result=snapshot.driving_test_last_result if snapshot else None,
        licence_issued=snapshot.licence_issued if snapshot else False,
        licence_number=snapshot.licence_number if snapshot else None,
        next_lesson=next_lesson,
        upcoming_appointments=appointments,
        credits=credits,
        journey=report.journey,
        lesson_counts=report.lesson_counts,
        learning_summary=report.learning_summary,
        theory_progress=report.theory_progress,
        readiness=report.readiness,
        skill_chart=report.skill_chart,
        theory_chart=report.theory_chart,
        recent_feedback=report.assessment_history[:5],
        unread_notifications=unread,
    )


def _build_instructor_action_links(
    student_id: str,
    vehicle_category: PracticalVehicleCategory,
    booking_id: str | None = None,
) -> InstructorActionLinks:
    base_assess = f"/assessments?student_id={student_id}&vehicle_category={vehicle_category.value}"
    assess_url = f"{base_assess}&lesson_id={booking_id}" if booking_id else base_assess
    return InstructorActionLinks(
        assessment_url=assess_url,
        assign_resource_url=f"/learning/manage?student_id={student_id}",
        readiness_url=f"{base_assess}#readiness",
        progress_report_url=f"/progress-report?student_id={student_id}&vehicle_category={vehicle_category.value}",
    )


def _get_instructor_student_ids(db: Session, instructor_id: str) -> list[str]:
    """Find students assigned to, scheduled with, or recently assessed by this instructor."""
    if instructor_id.isdecimal():
        return sorted(instructor_students(db, int(instructor_id)))
    snapshots = db.scalars(select(StudentLifecycleSnapshot)).all()
    student_ids: set[str] = set()
    for snap in snapshots:
        if snap.assigned_instructor_id == instructor_id:
            student_ids.add(snap.student_id)
        elif snap.next_booking and snap.next_booking.get("instructor_id") == instructor_id:
            student_ids.add(snap.student_id)
    return sorted(student_ids)


def is_instructor_authorized_for_student(
    db: Session, instructor_id: str, student_id: str
) -> bool:
    """Allow an instructor to inspect a student if assigned, scheduled with them, or prior assessor."""
    if instructor_id.isdecimal():
        return student_id in instructor_students(db, int(instructor_id))
    snap = db.get(StudentLifecycleSnapshot, student_id)
    if snap is not None:
        if snap.assigned_instructor_id == instructor_id:
            return True
        if snap.next_booking and snap.next_booking.get("instructor_id") == instructor_id:
            return True
    prior = db.scalar(
        select(LessonAssessment.id)
        .where(
            LessonAssessment.student_id == student_id,
            LessonAssessment.instructor_id == instructor_id,
        )
        .limit(1)
    )
    return prior is not None


def build_instructor_dashboard(
    db: Session,
    instructor_id: str,
    *,
    instructor_name: str | None = None,
) -> InstructorDashboardRead:
    """Assemble assigned students, cross-instructor handover stats and operations timetable links."""
    student_ids = _get_instructor_student_ids(db, instructor_id)
    cards: list[InstructorStudentCard] = []
    timetable: list[TimetableSlotItem] = []

    for student_id in student_ids:
        snap = student_snapshot(db, student_id)
        raw_cat = snap.vehicle_category if snap else "four_wheeler"
        practical_cat = _practical_category_for(raw_cat, None)

        journey = build_journey_progress(db, student_id, vehicle_category=practical_cat, snapshot=snap)
        mastery = assessments_service.get_student_mastery(db, student_id, practical_cat)
        readiness = assessments_service.get_student_readiness(db, student_id, practical_cat)
        theory = exam_service.get_student_theory_progress(db, student_id)
        history_page = assessments_service.list_student_assessments(
            db, student_id, Pagination(page=1, page_size=50), vehicle_category=practical_cat
        )
        history = history_page.items
        other_feedback = [a for a in history if a.instructor_id != instructor_id]
        latest = history[0] if history else None

        next_booking = (
            BookingSnapshot.model_validate(snap.next_booking)
            if snap and snap.next_booking
            else None
        )
        links = _build_instructor_action_links(
            student_id,
            practical_cat,
            booking_id=next_booking.booking_id if next_booking else None,
        )

        recurring = [w.weakness for w in mastery.recurring_weaknesses]
        weak_topics = [t.topic for t in theory.weak_topics]
        completed_lessons = max(
            snap.practical_lessons_completed if snap else 0,
            mastery.assessed_lessons_count,
        )
        required_lessons = snap.practical_lessons_required if snap else 15

        cards.append(
            InstructorStudentCard(
                student_id=student_id,
                student_name=snap.student_name if snap else None,
                vehicle_category=practical_cat,
                current_stage=journey.current_stage,
                overall_journey_pct=journey.overall_journey_pct,
                completed_lessons=completed_lessons,
                required_lessons=required_lessons,
                practical_mastery_pct=mastery.overall_mastery_pct,
                readiness_status=readiness.readiness_status,
                recommended_for_driving_test=readiness.is_recommended_for_driving_test,
                theory_avg_score_pct=theory.average_score_pct,
                weak_topics=weak_topics,
                recurring_weaknesses=recurring,
                prior_lessons_count=len(history),
                other_instructors_feedback_count=len(other_feedback),
                latest_feedback_summary=latest.feedback if latest else None,
                latest_feedback_by=(latest.instructor_name or latest.instructor_id) if latest else None,
                next_lesson_focus=latest.next_lesson_focus if latest else None,
                next_booking=next_booking,
                action_links=links,
            )
        )

        if not instructor_id.isdecimal() and next_booking and (
            next_booking.instructor_id == instructor_id
            or (next_booking.instructor_id is None and snap and snap.assigned_instructor_id == instructor_id)
        ):
            timetable.append(
                TimetableSlotItem(
                    booking_id=next_booking.booking_id,
                    student_id=student_id,
                    student_name=snap.student_name if snap else None,
                    scheduled_at=next_booking.scheduled_at,
                    vehicle_category=next_booking.vehicle_category,
                    route_name=next_booking.route_name,
                    pickup_point=next_booking.pickup_point,
                    dropoff_point=next_booking.dropoff_point,
                    status=next_booking.status,
                    weaknesses=recurring[:5],
                    readiness_status=readiness.readiness_status,
                    action_links=links,
                )
            )

    # The student summary only contains one booking. Include every upcoming
    # lesson for this instructor, including a second category or later slot.
    if instructor_id.isdecimal():
        by_student = {card.student_id: card for card in cards}
        rows = db.execute(select(Booking, Route.name).outerjoin(Route, Booking.route_id == Route.id).where(
            Booking.instructor_id == int(instructor_id), Booking.status == "confirmed",
            Booking.kind.in_(["trial", "practical"]), Booking.start_at >= _utcnow(),
        ))
        for booking, route_name in rows:
            card = by_student.get(str(booking.student_id))
            if card is None:
                continue
            category = PracticalVehicleCategory(booking.category)
            timetable.append(TimetableSlotItem(
                booking_id=str(booking.id), student_id=card.student_id, student_name=card.student_name,
                scheduled_at=booking.start_at, vehicle_category=category, route_name=route_name,
                pickup_point=booking.pickup, dropoff_point=booking.dropoff, status=booking.status,
                weaknesses=card.recurring_weaknesses[:5], readiness_status=card.readiness_status,
                action_links=_build_instructor_action_links(card.student_id, category, str(booking.id)),
            ))
    timetable.sort(key=lambda slot: slot.scheduled_at)
    unread = notifications_service.get_unread_count(db, instructor_id)

    return InstructorDashboardRead(
        school_timezone=settings_for(db)["timezone_name"],
        generated_at=_utcnow(),
        instructor_id=instructor_id,
        instructor_name=instructor_name,
        assigned_students_count=len(cards),
        assigned_students=cards,
        upcoming_timetable=timetable,
        unread_notifications=unread,
    )


def build_instructor_student_handover(
    db: Session,
    student_id: str,
    actor: AuthenticatedUser,
    *,
    vehicle_category: PracticalVehicleCategory | None = None,
) -> InstructorHandoverRead:
    """Return prior lesson history, feedback from OTHER instructors, weaknesses and action links."""
    if actor.role == UserRole.INSTRUCTOR and not is_instructor_authorized_for_student(
        db, actor.user_id, student_id
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Instructors may only access handover records for students assigned to or taught by them.",
        )

    snap = student_snapshot(db, student_id, vehicle_category)
    raw_cat = snap.vehicle_category if snap else (vehicle_category.value if vehicle_category else "four_wheeler")
    practical_cat = _practical_category_for(raw_cat, vehicle_category)

    journey = build_journey_progress(db, student_id, vehicle_category=practical_cat, snapshot=snap)
    mastery = assessments_service.get_student_mastery(db, student_id, practical_cat)
    readiness = assessments_service.get_student_readiness(db, student_id, practical_cat)
    theory = exam_service.get_student_theory_progress(db, student_id)
    learning_sum = learning_service.get_student_learning_summary(db, student_id)
    history = assessments_service.list_student_assessments(
        db, student_id, Pagination(page=1, page_size=50), vehicle_category=practical_cat
    ).items
    other_feedback = [a for a in history if a.instructor_id != actor.user_id]

    next_booking = (
        BookingSnapshot.model_validate(snap.next_booking)
        if snap and snap.next_booking
        else None
    )
    links = _build_instructor_action_links(
        student_id,
        practical_cat,
        booking_id=next_booking.booking_id if next_booking else None,
    )

    return InstructorHandoverRead(
        generated_at=_utcnow(),
        student_id=student_id,
        student_name=snap.student_name if snap else None,
        vehicle_category=practical_cat,
        journey=journey,
        prior_lesson_history=history,
        feedback_from_other_instructors=other_feedback,
        weak_skills=[s.rubric_name for s in mastery.weak_skills],
        recurring_weaknesses=[w.weakness for w in mastery.recurring_weaknesses],
        weak_theory_topics=[t.topic for t in theory.weak_topics],
        practical_mastery_pct=mastery.overall_mastery_pct,
        readiness_status=readiness.readiness_status,
        recommended_for_driving_test=readiness.is_recommended_for_driving_test,
        learning_summary=learning_sum,
        next_booking=next_booking,
        action_links=links,
    )
