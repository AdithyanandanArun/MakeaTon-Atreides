"""Record 2W/4W practical skill assessments, cross-instructor handover feedback and driving readiness."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.contracts import Page
from app.api.learning import AuthenticatedUser
from app.core.pagination import Pagination
from app.modules.assessments.models import (
    DrivingReadinessRecord,
    LessonAssessment,
    LessonSkillRating,
    SkillRubricItem,
)
from app.modules.assessments.schemas import (
    DrivingReadinessSummary,
    LessonAssessmentCreate,
    LessonAssessmentRead,
    PracticalMasterySummary,
    PracticalVehicleCategory,
    ReadinessDecisionCreate,
    ReadinessDecisionRead,
    ReadinessStatus,
    RecurringWeakness,
    SkillMasteryItem,
    SkillRatingRead,
    SkillRubricCreate,
    SkillRubricRead,
    SkillTrend,
    TestRecommendation,
)

DEFAULT_RUBRICS: tuple[dict[str, object], ...] = (
    # Two-wheeler rubric
    {
        "code": "2w_balance_posture",
        "name": "Balance & Riding Posture",
        "description": "Foot placement, body posture, low-speed balance and starting smoothly.",
        "vehicle_category": "two_wheeler",
        "weight": 1.2,
        "display_order": 1,
    },
    {
        "code": "2w_throttle_clutch",
        "name": "Throttle, Clutch & Gear Control",
        "description": "Smooth acceleration, clutch modulation and timely gear transitions.",
        "vehicle_category": "two_wheeler",
        "weight": 1.2,
        "display_order": 2,
    },
    {
        "code": "2w_figure_eight",
        "name": "Slow-Speed Figure-8 & Turning",
        "description": "Controlled tight turns, head-turn vision and steady balance without dabbing.",
        "vehicle_category": "two_wheeler",
        "weight": 1.3,
        "display_order": 3,
    },
    {
        "code": "2w_braking_control",
        "name": "Progressive Braking & Stopping",
        "description": "Coordinated front/rear braking, emergency stop control and stopping distances.",
        "vehicle_category": "two_wheeler",
        "weight": 1.2,
        "display_order": 4,
    },
    {
        "code": "2w_traffic_awareness",
        "name": "Mirrors, Signalling & Traffic Awareness",
        "description": "Indicator discipline, shoulder checks, lane position and hazard anticipation.",
        "vehicle_category": "two_wheeler",
        "weight": 1.1,
        "display_order": 5,
    },
    # Four-wheeler rubric
    {
        "code": "4w_cockpit_mirrors",
        "name": "Cockpit Drill, Mirrors & Blind Spots",
        "description": "Seat/mirror setup, seatbelt check and routine mirror-signal-blind-spot checks.",
        "vehicle_category": "four_wheeler",
        "weight": 1.0,
        "display_order": 1,
    },
    {
        "code": "4w_clutch_gears",
        "name": "Clutch Bite Point & Gear Shifting",
        "description": "Stall-free take-offs, smooth gear selection and rev matching.",
        "vehicle_category": "four_wheeler",
        "weight": 1.2,
        "display_order": 2,
    },
    {
        "code": "4w_steering_lane",
        "name": "Steering Control & Lane Discipline",
        "description": "Push-pull steering, centered lane positioning and clean cornering lines.",
        "vehicle_category": "four_wheeler",
        "weight": 1.2,
        "display_order": 3,
    },
    {
        "code": "4w_parking_reverse",
        "name": "Parallel Parking & Reverse Control",
        "description": "Controlled reversing, spatial judgement and H-track/parallel bay parking.",
        "vehicle_category": "four_wheeler",
        "weight": 1.3,
        "display_order": 4,
    },
    {
        "code": "4w_slope_start",
        "name": "Slope / Hill Start Control",
        "description": "Handbrake-assisted hill starts without rollback or wheelspin.",
        "vehicle_category": "four_wheeler",
        "weight": 1.2,
        "display_order": 5,
    },
    {
        "code": "4w_defensive_driving",
        "name": "Defensive Driving & Junction Handling",
        "description": "Safe following distance, pedestrian yield, right-of-way judgement and hazard response.",
        "vehicle_category": "four_wheeler",
        "weight": 1.3,
        "display_order": 6,
    },
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def ensure_default_rubrics(db: Session) -> None:
    """Idempotently seed standard 2W and 4W skill rubrics if missing."""
    existing_codes = set(db.scalars(select(SkillRubricItem.code)).all())
    missing = [item for item in DEFAULT_RUBRICS if item["code"] not in existing_codes]
    if not missing:
        return
    for item in missing:
        db.add(SkillRubricItem(**item))
    db.commit()


def list_rubrics(
    db: Session,
    *,
    vehicle_category: PracticalVehicleCategory | None = None,
    include_inactive: bool = False,
) -> list[SkillRubricRead]:
    ensure_default_rubrics(db)
    stmt = select(SkillRubricItem)
    if not include_inactive:
        stmt = stmt.where(SkillRubricItem.is_active.is_(True))
    if vehicle_category is not None:
        stmt = stmt.where(SkillRubricItem.vehicle_category == vehicle_category.value)
    stmt = stmt.order_by(SkillRubricItem.vehicle_category.asc(), SkillRubricItem.display_order.asc())
    return [SkillRubricRead.model_validate(row) for row in db.scalars(stmt).all()]


def create_rubric_item(db: Session, payload: SkillRubricCreate) -> SkillRubricRead:
    ensure_default_rubrics(db)
    item = SkillRubricItem(
        code=payload.code.strip().lower(),
        name=payload.name.strip(),
        description=payload.description.strip(),
        vehicle_category=payload.vehicle_category.value,
        weight=payload.weight,
        display_order=payload.display_order,
    )
    db.add(item)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A skill rubric item with this code already exists.",
        ) from exc
    db.refresh(item)
    return SkillRubricRead.model_validate(item)


def read_assessment(assessment: LessonAssessment) -> LessonAssessmentRead:
    ratings = [
        SkillRatingRead(
            rubric_item_id=r.rubric_item_id,
            rubric_code=r.rubric_item.code,
            rubric_name=r.rubric_item.name,
            score=r.score,
            notes=r.notes,
        )
        for r in sorted(assessment.skill_ratings, key=lambda x: x.rubric_item.display_order)
    ]
    avg_score = round(sum(r.score for r in ratings) / len(ratings), 2) if ratings else 0.0
    return LessonAssessmentRead(
        id=assessment.id,
        lesson_id=assessment.lesson_id,
        lesson_status=assessment.lesson_status,
        student_id=assessment.student_id,
        instructor_id=assessment.instructor_id,
        instructor_name=assessment.instructor_name,
        vehicle_category=PracticalVehicleCategory(assessment.vehicle_category),
        lesson_date=_ensure_utc(assessment.lesson_date),
        objectives=assessment.objectives,
        suggested_objective=assessment.suggested_objective,
        override_reason=assessment.override_reason,
        weaknesses=list(assessment.weaknesses or []),
        feedback=assessment.feedback,
        next_lesson_focus=assessment.next_lesson_focus,
        test_recommendation=TestRecommendation(assessment.test_recommendation),
        lesson_average_score=avg_score,
        skill_ratings=ratings,
        created_at=_ensure_utc(assessment.created_at),
    )


def create_lesson_assessment(
    db: Session, payload: LessonAssessmentCreate, actor: AuthenticatedUser
) -> LessonAssessmentRead:
    ensure_default_rubrics(db)

    rubric_ids = [r.rubric_item_id for r in payload.skill_ratings]
    rubrics = db.scalars(
        select(SkillRubricItem).where(
            SkillRubricItem.id.in_(rubric_ids),
            SkillRubricItem.is_active.is_(True),
        )
    ).all()
    rubrics_by_id = {r.id: r for r in rubrics}
    if len(rubrics_by_id) != len(rubric_ids):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="One or more skill rubric items were not found.",
        )

    for rubric in rubrics:
        if rubric.vehicle_category != payload.vehicle_category.value:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Skill '{rubric.name}' belongs to {rubric.vehicle_category}, not {payload.vehicle_category.value}.",
            )

    cleaned_weaknesses = [w.strip() for w in payload.weaknesses if w and w.strip()]
    assessment = LessonAssessment(
        lesson_id=payload.lesson_id.strip(),
        lesson_status="completed",
        student_id=payload.student_id.strip(),
        instructor_id=actor.user_id,
        instructor_name=actor.full_name or actor.user_id,
        vehicle_category=payload.vehicle_category.value,
        lesson_date=_ensure_utc(payload.lesson_date) if payload.lesson_date else _utcnow(),
        objectives=payload.objectives.strip(),
        suggested_objective=(payload.suggested_objective or "").strip() or None,
        override_reason=(payload.override_reason or "").strip() or None,
        weaknesses=cleaned_weaknesses,
        feedback=payload.feedback.strip(),
        next_lesson_focus=payload.next_lesson_focus.strip(),
        test_recommendation=payload.test_recommendation.value,
    )
    for rating_in in payload.skill_ratings:
        assessment.skill_ratings.append(
            LessonSkillRating(
                rubric_item_id=rating_in.rubric_item_id,
                score=rating_in.score,
                notes=rating_in.notes.strip() if rating_in.notes else None,
            )
        )

    db.add(assessment)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An assessment already exists for this completed lesson and student.",
        ) from exc

    loaded = db.scalar(
        select(LessonAssessment)
        .options(selectinload(LessonAssessment.skill_ratings).selectinload(LessonSkillRating.rubric_item))
        .where(LessonAssessment.id == assessment.id)
    )
    assert loaded is not None
    return read_assessment(loaded)


def list_student_assessments(
    db: Session,
    student_id: str,
    pagination: Pagination,
    *,
    vehicle_category: PracticalVehicleCategory | None = None,
) -> Page[LessonAssessmentRead]:
    """Return prior lesson assessments across all instructors for handover continuity."""
    conditions = [LessonAssessment.student_id == student_id]
    if vehicle_category is not None:
        conditions.append(LessonAssessment.vehicle_category == vehicle_category.value)
    where_clause = and_(*conditions)

    total = db.scalar(select(func.count()).select_from(LessonAssessment).where(where_clause)) or 0
    rows = db.scalars(
        select(LessonAssessment)
        .options(selectinload(LessonAssessment.skill_ratings).selectinload(LessonSkillRating.rubric_item))
        .where(where_clause)
        .order_by(LessonAssessment.lesson_date.desc(), LessonAssessment.created_at.desc())
        .offset(pagination.offset)
        .limit(pagination.page_size)
    ).all()
    return Page(
        items=[read_assessment(row) for row in rows],
        page=pagination.page,
        page_size=pagination.page_size,
        total=int(total),
    )


def get_student_mastery(
    db: Session,
    student_id: str,
    vehicle_category: PracticalVehicleCategory,
) -> PracticalMasterySummary:
    """Calculate weighted practical skill mastery independently of readiness approval."""
    ensure_default_rubrics(db)
    rubrics = db.scalars(
        select(SkillRubricItem)
        .where(
            SkillRubricItem.vehicle_category == vehicle_category.value,
            SkillRubricItem.is_active.is_(True),
        )
        .order_by(SkillRubricItem.display_order.asc())
    ).all()

    assessments = db.scalars(
        select(LessonAssessment)
        .options(selectinload(LessonAssessment.skill_ratings))
        .where(
            LessonAssessment.student_id == student_id,
            LessonAssessment.vehicle_category == vehicle_category.value,
        )
        .order_by(LessonAssessment.lesson_date.asc(), LessonAssessment.created_at.asc())
    ).all()

    scores_by_rubric: dict[str, list[int]] = defaultdict(list)
    weakness_counter: Counter[str] = Counter()
    for assessment in assessments:
        for w in assessment.weaknesses or []:
            cleaned = w.strip()
            if cleaned:
                weakness_counter[cleaned.lower()] += 1
        for rating in assessment.skill_ratings:
            scores_by_rubric[rating.rubric_item_id].append(rating.score)

    skills: list[SkillMasteryItem] = []
    weighted_sum = 0.0
    total_weight = 0.0

    for rubric in rubrics:
        history = scores_by_rubric.get(rubric.id, [])
        if history:
            latest = history[-1]
            avg = round(sum(history) / len(history), 2)
            mastery_pct = round((latest / 5.0) * 100.0, 1)
            if len(history) >= 2:
                if history[-1] > history[-2]:
                    trend = SkillTrend.IMPROVING
                elif history[-1] < history[-2]:
                    trend = SkillTrend.DECLINING
                else:
                    trend = SkillTrend.STEADY
            else:
                trend = SkillTrend.STEADY
            is_weak = latest <= 2 or avg < 3.0
            weighted_sum += mastery_pct * rubric.weight
            total_weight += rubric.weight
        else:
            latest = None
            avg = None
            mastery_pct = 0.0
            trend = SkillTrend.STEADY
            is_weak = False

        skills.append(
            SkillMasteryItem(
                rubric_item_id=rubric.id,
                rubric_code=rubric.code,
                rubric_name=rubric.name,
                vehicle_category=vehicle_category,
                weight=rubric.weight,
                latest_score=latest,
                average_score=avg,
                mastery_pct=mastery_pct,
                times_rated=len(history),
                trend=trend,
                is_weak=is_weak,
            )
        )

    overall_mastery = round(weighted_sum / total_weight, 1) if total_weight > 0 else 0.0
    weak_skills = [s for s in skills if s.is_weak]
    recurring = [
        RecurringWeakness(weakness=name, occurrences=count)
        for name, count in weakness_counter.most_common(10)
    ]
    last_assessed = _ensure_utc(assessments[-1].lesson_date) if assessments else None

    return PracticalMasterySummary(
        student_id=student_id,
        vehicle_category=vehicle_category,
        assessed_lessons_count=len(assessments),
        overall_mastery_pct=overall_mastery,
        skills=skills,
        weak_skills=weak_skills,
        recurring_weaknesses=recurring,
        last_assessed_at=last_assessed,
    )


def record_readiness_decision(
    db: Session,
    student_id: str,
    payload: ReadinessDecisionCreate,
    actor: AuthenticatedUser,
) -> ReadinessDecisionRead:
    """Persist an explicit driving-test readiness approval/deferral separate from mastery."""
    if payload.source_assessment_id:
        assessment = db.get(LessonAssessment, payload.source_assessment_id)
        if (assessment is None or assessment.student_id != student_id
                or assessment.vehicle_category != payload.vehicle_category):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Referenced lesson assessment not found for this student.",
            )

    mastery = get_student_mastery(db, student_id, payload.vehicle_category)
    if payload.status == ReadinessStatus.READY_FOR_TEST and not mastery.assessed_lessons_count:
        raise HTTPException(409, "Record a practical assessment for this category before approving readiness.")
    record = DrivingReadinessRecord(
        student_id=student_id,
        vehicle_category=payload.vehicle_category.value,
        status=payload.status.value,
        recommended_by=actor.user_id,
        recommended_by_name=actor.full_name or actor.user_id,
        rationale=payload.rationale.strip(),
        mastery_snapshot_pct=mastery.overall_mastery_pct,
        source_assessment_id=payload.source_assessment_id,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return ReadinessDecisionRead.model_validate(record)


def get_student_readiness(
    db: Session,
    student_id: str,
    vehicle_category: PracticalVehicleCategory,
) -> DrivingReadinessSummary:
    """Return explicit readiness status alongside (but separate from) mastery for licensing & operations."""
    mastery = get_student_mastery(db, student_id, vehicle_category)
    decisions = db.scalars(
        select(DrivingReadinessRecord)
        .where(
            DrivingReadinessRecord.student_id == student_id,
            DrivingReadinessRecord.vehicle_category == vehicle_category.value,
        )
        .order_by(DrivingReadinessRecord.created_at.desc(), DrivingReadinessRecord.id.desc())
    ).all()

    latest_assessment = db.scalar(
        select(LessonAssessment)
        .where(
            LessonAssessment.student_id == student_id,
            LessonAssessment.vehicle_category == vehicle_category.value,
        )
        .order_by(LessonAssessment.lesson_date.desc(), LessonAssessment.created_at.desc())
        .limit(1)
    )

    history = [ReadinessDecisionRead.model_validate(d) for d in decisions]
    latest_decision = history[0] if history else None
    current_status = latest_decision.status if latest_decision else ReadinessStatus.NOT_READY
    latest_rec = (
        TestRecommendation(latest_assessment.test_recommendation)
        if latest_assessment is not None
        else None
    )

    return DrivingReadinessSummary(
        student_id=student_id,
        vehicle_category=vehicle_category,
        readiness_status=current_status,
        is_recommended_for_driving_test=(current_status == ReadinessStatus.READY_FOR_TEST),
        latest_lesson_recommendation=latest_rec,
        overall_mastery_pct=mastery.overall_mastery_pct,
        assessed_lessons_count=mastery.assessed_lessons_count,
        last_assessed_at=mastery.last_assessed_at,
        latest_decision=latest_decision,
        history=history,
    )


def coaching_progress(db: Session, student_id: str, category: PracticalVehicleCategory) -> dict:
    """Suggest a course objective from weak skills and return assessment score history."""
    from app.modules.courses.models import CourseEnrolment
    from app.modules.learning.models import LearningExam, LearningExamAttempt

    mastery = get_student_mastery(db, student_id, category)
    assessments = db.scalars(
        select(LessonAssessment).options(selectinload(LessonAssessment.skill_ratings))
        .where(LessonAssessment.student_id == student_id, LessonAssessment.vehicle_category == category.value)
        .order_by(LessonAssessment.lesson_date.asc(), LessonAssessment.created_at.asc(), LessonAssessment.id.asc())
    ).all()
    timeline = [{"lesson_date": _ensure_utc(a.lesson_date), "lesson_id": a.lesson_id,
                 "average_score": round(sum(r.score for r in a.skill_ratings) / len(a.skill_ratings), 2)}
                for a in assessments if a.skill_ratings]
    courses = []
    if student_id.isdecimal():
        courses = db.scalars(select(CourseEnrolment).where(
            CourseEnrolment.student_id == int(student_id), CourseEnrolment.status == "active"
        ).order_by(CourseEnrolment.purchased_at.desc(), CourseEnrolment.id.desc())).all()
    course = next((c for c in courses if category.value in c.vehicle_categories), None)
    items = (course.purchased_terms or {}).get("curriculum_items", []) if course else []
    weak = sorted(mastery.weak_skills, key=lambda skill: (skill.latest_score or 0, skill.average_score or 0))
    selected = None
    for skill in weak:
        selected = next((item for item in items if isinstance(item, dict) and
                         (str(item.get("skill", "")).lower() in skill.rubric_name.lower() or
                          skill.rubric_name.lower() in str(item.get("skill", "")).lower()) and
                         str(item.get("skill", "")).strip() and item.get("objective")), None)
        if selected:
            break
    completed_objectives = {a.objectives.strip().casefold() for a in assessments}
    next_item = next((item for item in items if isinstance(item, dict) and
                      str(item.get("objective") or "").strip() and
                      str(item["objective"]).strip().casefold() not in completed_objectives), None)
    objective = str(selected["objective"]).strip() if selected else (f"Practise {weak[0].rubric_name}." if weak else
                str(next_item["objective"]).strip() if next_item else "")
    basis = "weak skill and course curriculum" if selected else "weak skill" if weak else "course curriculum" if objective else "no outstanding course objectives"
    attempt = db.scalar(select(LearningExamAttempt).join(LearningExam).where(
        LearningExamAttempt.student_id == student_id,
        LearningExamAttempt.status == "submitted",
        LearningExamAttempt.submitted_at.is_not(None),
        LearningExam.vehicle_category.in_([category.value, "both"]),
    ).order_by(LearningExamAttempt.submitted_at.desc(), LearningExamAttempt.id.desc()).limit(1))
    theory = None
    if attempt:
        theory = {"score_pct": attempt.score_pct, "passed": attempt.passed,
                  "submitted_at": _ensure_utc(attempt.submitted_at)}
        if not attempt.passed:
            objective = "Review road rules from the latest theory result." + (" " + objective if objective else "")
            basis = "latest theory result" + (" and " + basis if basis != "no outstanding course objectives" else "")
    return {"objective": objective, "course_name": (course.purchased_terms or {}).get("course_name") if course else None,
            "basis": basis, "latest_theory": theory, "timeline": timeline}
