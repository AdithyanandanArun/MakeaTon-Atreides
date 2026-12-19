"""Manage question bank, timed quizzes/exams/mock tests, server-side grading and theory progress."""
from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException, status
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, selectinload

from app.api.contracts import Page
from app.core.pagination import Pagination
from app.api.learning import AuthenticatedUser, STAFF_ROLES
from app.modules.learning.models import (
    LearningExam,
    LearningExamAnswer,
    LearningExamAttempt,
    LearningExamQuestion,
    LearningQuestion,
)
from app.modules.learning.schemas import (
    AttemptResultRead,
    AttemptStartRead,
    AttemptStatus,
    AttemptSubmitRequest,
    AttemptSummaryRead,
    ExamCreate,
    ExamQuestionPrompt,
    ExamRead,
    ExamType,
    GradedQuestionReview,
    QuestionCreate,
    QuestionDifficulty,
    QuestionStaffRead,
    QuestionType,
    QuestionUpdate,
    TheoryProgressRead,
    TopicPerformance,
    VehicleCategory,
)

WEAK_TOPIC_THRESHOLD_PCT = 70.0


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _ensure_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def create_question(db: Session, payload: QuestionCreate, actor: AuthenticatedUser) -> QuestionStaffRead:
    question = LearningQuestion(
        question_type=payload.question_type.value,
        prompt=payload.prompt.strip(),
        options=[opt.strip() for opt in payload.options],
        correct_option_index=payload.correct_option_index,
        explanation=payload.explanation.strip(),
        topic=payload.topic.strip().lower(),
        vehicle_category=payload.vehicle_category.value,
        difficulty=payload.difficulty.value,
        road_sign_code=payload.road_sign_code.strip() if payload.road_sign_code else None,
        road_sign_image_url=payload.road_sign_image_url.strip() if payload.road_sign_image_url else None,
        source_publisher=payload.source_publisher.strip() if payload.source_publisher else None,
        source_url=payload.source_url.strip() if payload.source_url else None,
        created_by=actor.user_id,
    )
    db.add(question)
    db.commit()
    db.refresh(question)
    return QuestionStaffRead.model_validate(question)


def list_questions(
    db: Session,
    pagination: Pagination,
    *,
    question_type: QuestionType | None = None,
    topic: str | None = None,
    vehicle_category: VehicleCategory | None = None,
    difficulty: QuestionDifficulty | None = None,
    include_inactive: bool = False,
) -> Page[QuestionStaffRead]:
    conditions = []
    if not include_inactive:
        conditions.append(LearningQuestion.is_active.is_(True))
    if question_type is not None:
        conditions.append(LearningQuestion.question_type == question_type.value)
    if topic:
        conditions.append(LearningQuestion.topic == topic.strip().lower())
    if vehicle_category is not None:
        if vehicle_category == VehicleCategory.BOTH:
            conditions.append(LearningQuestion.vehicle_category == VehicleCategory.BOTH.value)
        else:
            conditions.append(
                LearningQuestion.vehicle_category.in_([vehicle_category.value, VehicleCategory.BOTH.value])
            )
    if difficulty is not None:
        conditions.append(LearningQuestion.difficulty == difficulty.value)

    where_clause = and_(*conditions) if conditions else True
    total = db.scalar(select(func.count()).select_from(LearningQuestion).where(where_clause)) or 0
    rows = db.scalars(
        select(LearningQuestion)
        .where(where_clause)
        .order_by(LearningQuestion.created_at.desc(), LearningQuestion.id.asc())
        .offset(pagination.offset)
        .limit(pagination.page_size)
    ).all()
    return Page(
        items=[QuestionStaffRead.model_validate(row) for row in rows],
        page=pagination.page,
        page_size=pagination.page_size,
        total=int(total),
    )


def update_question(db: Session, question_id: str, payload: QuestionUpdate) -> QuestionStaffRead:
    question = db.get(LearningQuestion, question_id)
    if question is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Question not found.")

    updates = payload.model_dump(exclude_unset=True)
    new_options = updates.get("options", question.options)
    if "options" in updates and updates["options"] is not None:
        cleaned = [opt.strip() for opt in updates["options"] if opt and opt.strip()]
        if len(cleaned) != len(updates["options"]):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="All answer options must be non-empty.",
            )
        new_options = cleaned
        updates["options"] = cleaned

    new_correct = updates.get("correct_option_index", question.correct_option_index)
    if new_correct >= len(new_options):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="correct_option_index must refer to one of the options.",
        )

    for text_field in ("prompt", "explanation", "road_sign_code", "road_sign_image_url", "source_publisher", "source_url"):
        if text_field in updates and updates[text_field] is not None:
            updates[text_field] = updates[text_field].strip()
    if "topic" in updates and updates["topic"] is not None:
        updates["topic"] = updates["topic"].strip().lower()
    if "vehicle_category" in updates and updates["vehicle_category"] is not None:
        updates["vehicle_category"] = updates["vehicle_category"].value
    if "difficulty" in updates and updates["difficulty"] is not None:
        updates["difficulty"] = updates["difficulty"].value

    for key, value in updates.items():
        setattr(question, key, value)
    question.updated_at = _utcnow()
    db.commit()
    db.refresh(question)
    return QuestionStaffRead.model_validate(question)


def _to_exam_read(exam: LearningExam) -> ExamRead:
    topics = sorted({eq.question.topic for eq in exam.exam_questions if eq.question is not None})
    return ExamRead(
        id=exam.id,
        title=exam.title,
        description=exam.description,
        exam_type=ExamType(exam.exam_type),
        vehicle_category=VehicleCategory(exam.vehicle_category),
        time_limit_minutes=exam.time_limit_minutes,
        pass_score_pct=exam.pass_score_pct,
        question_count=len(exam.exam_questions),
        topics=topics,
        is_published=exam.is_published,
        is_archived=exam.is_archived,
        created_by=exam.created_by,
        created_at=exam.created_at,
        updated_at=exam.updated_at,
    )


def create_exam(db: Session, payload: ExamCreate, actor: AuthenticatedUser) -> ExamRead:
    questions = db.scalars(
        select(LearningQuestion).where(
            LearningQuestion.id.in_(payload.question_ids),
            LearningQuestion.is_active.is_(True),
        )
    ).all()
    by_id = {q.id: q for q in questions}
    missing = [qid for qid in payload.question_ids if qid not in by_id]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Some active questions were not found: {', '.join(missing[:3])}",
        )

    exam = LearningExam(
        title=payload.title.strip(),
        description=payload.description.strip(),
        exam_type=payload.exam_type.value,
        vehicle_category=payload.vehicle_category.value,
        time_limit_minutes=payload.time_limit_minutes,
        pass_score_pct=payload.pass_score_pct,
        is_published=payload.is_published,
        created_by=actor.user_id,
    )
    for position, qid in enumerate(payload.question_ids, start=1):
        exam.exam_questions.append(LearningExamQuestion(question_id=qid, position=position))

    db.add(exam)
    db.commit()
    loaded = db.scalar(
        select(LearningExam)
        .options(selectinload(LearningExam.exam_questions).selectinload(LearningExamQuestion.question))
        .where(LearningExam.id == exam.id)
    )
    assert loaded is not None
    return _to_exam_read(loaded)


def list_exams(
    db: Session,
    actor: AuthenticatedUser,
    pagination: Pagination,
    *,
    exam_type: ExamType | None = None,
    vehicle_category: VehicleCategory | None = None,
    include_archived: bool = False,
) -> Page[ExamRead]:
    conditions = []
    if actor.role not in STAFF_ROLES:
        conditions.append(LearningExam.is_archived.is_(False))
        conditions.append(LearningExam.is_published.is_(True))
    elif not include_archived:
        conditions.append(LearningExam.is_archived.is_(False))

    if exam_type is not None:
        conditions.append(LearningExam.exam_type == exam_type.value)
    if vehicle_category is not None:
        if vehicle_category == VehicleCategory.BOTH:
            conditions.append(LearningExam.vehicle_category == VehicleCategory.BOTH.value)
        else:
            conditions.append(
                LearningExam.vehicle_category.in_([vehicle_category.value, VehicleCategory.BOTH.value])
            )

    where_clause = and_(*conditions) if conditions else True
    total = db.scalar(select(func.count()).select_from(LearningExam).where(where_clause)) or 0
    rows = db.scalars(
        select(LearningExam)
        .options(selectinload(LearningExam.exam_questions).selectinload(LearningExamQuestion.question))
        .where(where_clause)
        .order_by(LearningExam.created_at.desc(), LearningExam.id.asc())
        .offset(pagination.offset)
        .limit(pagination.page_size)
    ).all()
    return Page(
        items=[_to_exam_read(row) for row in rows],
        page=pagination.page,
        page_size=pagination.page_size,
        total=int(total),
    )


def _get_exam_with_questions_or_404(db: Session, exam_id: str) -> LearningExam:
    exam = db.scalar(
        select(LearningExam)
        .options(selectinload(LearningExam.exam_questions).selectinload(LearningExamQuestion.question))
        .where(LearningExam.id == exam_id)
    )
    if exam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found.")
    return exam


def get_exam(db: Session, exam_id: str, actor: AuthenticatedUser) -> ExamRead:
    exam = _get_exam_with_questions_or_404(db, exam_id)
    if actor.role not in STAFF_ROLES and (exam.is_archived or not exam.is_published):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam not found.")
    return _to_exam_read(exam)


def _build_attempt_start(attempt: LearningExamAttempt, exam: LearningExam) -> AttemptStartRead:
    prompts = [
        ExamQuestionPrompt(
            question_id=eq.question.id,
            position=eq.position,
            question_type=QuestionType(eq.question.question_type),
            prompt=eq.question.prompt,
            options=list(eq.question.options),
            topic=eq.question.topic,
            road_sign_code=eq.question.road_sign_code,
            road_sign_image_url=eq.question.road_sign_image_url,
        )
        for eq in sorted(exam.exam_questions, key=lambda item: item.position)
    ]
    return AttemptStartRead(
        attempt_id=attempt.id,
        exam_id=exam.id,
        exam_title=exam.title,
        exam_type=ExamType(exam.exam_type),
        student_id=attempt.student_id,
        status=AttemptStatus(attempt.status),
        started_at=_ensure_utc(attempt.started_at),
        expires_at=_ensure_utc(attempt.expires_at),
        time_limit_minutes=exam.time_limit_minutes,
        pass_score_pct=exam.pass_score_pct,
        total_questions=attempt.total_questions,
        questions=prompts,
    )


def start_exam_attempt(
    db: Session, exam_id: str, student_id: str, actor: AuthenticatedUser
) -> AttemptStartRead:
    exam = _get_exam_with_questions_or_404(db, exam_id)
    if exam.is_archived or (actor.role not in STAFF_ROLES and not exam.is_published):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam is not available.")
    if not exam.exam_questions:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Exam has no questions configured.",
        )

    now = _utcnow()
    attempt = LearningExamAttempt(
        exam_id=exam.id,
        student_id=student_id,
        status=AttemptStatus.IN_PROGRESS.value,
        started_at=now,
        expires_at=now + timedelta(minutes=exam.time_limit_minutes),
        total_questions=len(exam.exam_questions),
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return _build_attempt_start(attempt, exam)


def _compute_topic_performance(answers: list[LearningExamAnswer]) -> list[TopicPerformance]:
    totals: dict[str, int] = defaultdict(int)
    corrects: dict[str, int] = defaultdict(int)
    for ans in answers:
        totals[ans.topic] += 1
        if ans.is_correct:
            corrects[ans.topic] += 1

    performance = []
    for topic, total in totals.items():
        correct = corrects[topic]
        accuracy = round((correct / total) * 100.0, 1) if total else 0.0
        performance.append(
            TopicPerformance(
                topic=topic,
                total_answered=total,
                correct_count=correct,
                accuracy_pct=accuracy,
                is_weak=accuracy < WEAK_TOPIC_THRESHOLD_PCT,
            )
        )
    performance.sort(key=lambda item: (item.accuracy_pct, item.topic))
    return performance


def _build_attempt_result(attempt: LearningExamAttempt, exam: LearningExam) -> AttemptResultRead:
    answers_by_q = {ans.question_id: ans for ans in attempt.answers}
    review = []
    for eq in sorted(exam.exam_questions, key=lambda item: item.position):
        q = eq.question
        ans = answers_by_q.get(q.id)
        review.append(
            GradedQuestionReview(
                question_id=q.id,
                position=eq.position,
                question_type=QuestionType(q.question_type),
                prompt=q.prompt,
                options=list(q.options),
                topic=q.topic,
                road_sign_code=q.road_sign_code,
                selected_option_index=ans.selected_option_index if ans else None,
                correct_option_index=q.correct_option_index,
                is_correct=ans.is_correct if ans else False,
                explanation=q.explanation,
            )
        )

    return AttemptResultRead(
        attempt_id=attempt.id,
        exam_id=exam.id,
        exam_title=exam.title,
        exam_type=ExamType(exam.exam_type),
        student_id=attempt.student_id,
        status=AttemptStatus(attempt.status),
        started_at=_ensure_utc(attempt.started_at),
        expires_at=_ensure_utc(attempt.expires_at),
        submitted_at=_ensure_utc(attempt.submitted_at) if attempt.submitted_at else None,
        total_questions=attempt.total_questions,
        correct_count=attempt.correct_count,
        score_pct=attempt.score_pct,
        passed=attempt.passed,
        pass_score_pct=exam.pass_score_pct,
        review=review,
        topic_breakdown=_compute_topic_performance(list(attempt.answers)),
    )


def submit_exam_attempt(
    db: Session,
    attempt_id: str,
    payload: AttemptSubmitRequest,
    actor: AuthenticatedUser,
) -> AttemptResultRead:
    attempt = db.scalar(
        select(LearningExamAttempt)
        .options(selectinload(LearningExamAttempt.answers))
        .where(LearningExamAttempt.id == attempt_id)
    )
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found.")

    if actor.role not in STAFF_ROLES and actor.effective_student_id != attempt.student_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Students may only submit their own attempts.",
        )

    if attempt.status != AttemptStatus.IN_PROGRESS.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This exam attempt has already been graded.",
        )

    exam = _get_exam_with_questions_or_404(db, attempt.exam_id)
    submitted_map: dict[str, int | None] = {}
    for ans_in in payload.answers:
        submitted_map[ans_in.question_id] = ans_in.selected_option_index

    exam_questions = sorted(exam.exam_questions, key=lambda item: item.position)
    valid_q_ids = {eq.question_id for eq in exam_questions}
    for qid in submitted_map:
        if qid not in valid_q_ids:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Question {qid} does not belong to this exam.",
            )

    now = _utcnow()
    is_timed_out = now > _ensure_utc(attempt.expires_at)

    correct_count = 0
    graded_answers: list[LearningExamAnswer] = []
    for eq in exam_questions:
        q = eq.question
        selected = submitted_map.get(q.id)
        if selected is not None and selected >= len(q.options):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Selected option index out of range for question {q.id}.",
            )
        is_correct = selected is not None and selected == q.correct_option_index
        if is_correct:
            correct_count += 1
        graded_answers.append(
            LearningExamAnswer(
                attempt_id=attempt.id,
                question_id=q.id,
                selected_option_index=selected,
                is_correct=is_correct,
                topic=q.topic,
            )
        )

    total_q = len(exam_questions)
    score_pct = round((correct_count / total_q) * 100.0, 1) if total_q else 0.0
    attempt.status = AttemptStatus.TIMED_OUT.value if is_timed_out else AttemptStatus.SUBMITTED.value
    attempt.submitted_at = now
    attempt.total_questions = total_q
    attempt.correct_count = correct_count
    attempt.score_pct = score_pct
    attempt.passed = score_pct >= exam.pass_score_pct

    db.add_all(graded_answers)
    db.commit()

    refreshed = db.scalar(
        select(LearningExamAttempt)
        .options(selectinload(LearningExamAttempt.answers))
        .where(LearningExamAttempt.id == attempt.id)
    )
    assert refreshed is not None
    return _build_attempt_result(refreshed, exam)


def get_attempt_detail(
    db: Session, attempt_id: str, actor: AuthenticatedUser
) -> AttemptStartRead | AttemptResultRead:
    attempt = db.scalar(
        select(LearningExamAttempt)
        .options(selectinload(LearningExamAttempt.answers))
        .where(LearningExamAttempt.id == attempt_id)
    )
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Exam attempt not found.")
    if actor.role not in STAFF_ROLES and actor.effective_student_id != attempt.student_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Students may only access their own attempts.",
        )
    exam = _get_exam_with_questions_or_404(db, attempt.exam_id)
    if attempt.status == AttemptStatus.IN_PROGRESS.value:
        return _build_attempt_start(attempt, exam)
    return _build_attempt_result(attempt, exam)


def _to_attempt_summary(attempt: LearningExamAttempt) -> AttemptSummaryRead:
    return AttemptSummaryRead(
        attempt_id=attempt.id,
        exam_id=attempt.exam_id,
        exam_title=attempt.exam.title,
        exam_type=ExamType(attempt.exam.exam_type),
        student_id=attempt.student_id,
        status=AttemptStatus(attempt.status),
        started_at=_ensure_utc(attempt.started_at),
        expires_at=_ensure_utc(attempt.expires_at),
        submitted_at=_ensure_utc(attempt.submitted_at) if attempt.submitted_at else None,
        total_questions=attempt.total_questions,
        correct_count=attempt.correct_count,
        score_pct=attempt.score_pct,
        passed=attempt.passed,
        pass_score_pct=attempt.exam.pass_score_pct,
    )


def list_student_attempts(
    db: Session,
    student_id: str,
    pagination: Pagination,
    *,
    exam_type: ExamType | None = None,
) -> Page[AttemptSummaryRead]:
    stmt = (
        select(LearningExamAttempt)
        .join(LearningExam, LearningExamAttempt.exam_id == LearningExam.id)
        .options(selectinload(LearningExamAttempt.exam))
        .where(LearningExamAttempt.student_id == student_id)
    )
    count_stmt = (
        select(func.count())
        .select_from(LearningExamAttempt)
        .join(LearningExam, LearningExamAttempt.exam_id == LearningExam.id)
        .where(LearningExamAttempt.student_id == student_id)
    )
    if exam_type is not None:
        stmt = stmt.where(LearningExam.exam_type == exam_type.value)
        count_stmt = count_stmt.where(LearningExam.exam_type == exam_type.value)

    total = db.scalar(count_stmt) or 0
    rows = db.scalars(
        stmt.order_by(LearningExamAttempt.started_at.desc(), LearningExamAttempt.id.asc())
        .offset(pagination.offset)
        .limit(pagination.page_size)
    ).all()
    return Page(
        items=[_to_attempt_summary(r) for r in rows],
        page=pagination.page,
        page_size=pagination.page_size,
        total=int(total),
    )


def get_student_theory_progress(db: Session, student_id: str) -> TheoryProgressRead:
    """Compute weak topics, attempt trends and LL theory readiness for students, licensing and staff."""
    attempts = db.scalars(
        select(LearningExamAttempt)
        .options(
            selectinload(LearningExamAttempt.exam),
            selectinload(LearningExamAttempt.answers),
        )
        .where(LearningExamAttempt.student_id == student_id)
        .order_by(LearningExamAttempt.started_at.desc(), LearningExamAttempt.id.asc())
    ).all()

    graded = [a for a in attempts if a.status != AttemptStatus.IN_PROGRESS.value]
    passed = [a for a in graded if a.passed]

    quizzes = sum(1 for a in graded if a.exam.exam_type == ExamType.ROAD_SIGN_QUIZ.value)
    practice = sum(1 for a in graded if a.exam.exam_type == ExamType.PRACTICE_EXAM.value)
    mocks = [a for a in graded if a.exam.exam_type == ExamType.LL_MOCK_TEST.value]

    avg_score = round(sum(a.score_pct for a in graded) / len(graded), 1) if graded else 0.0
    best_score = max((a.score_pct for a in graded), default=0.0)
    latest_score = graded[0].score_pct if graded else None
    best_mock = max((a.score_pct for a in mocks), default=None)
    mock_passed = any(a.passed for a in mocks)

    all_answers = [ans for attempt in graded for ans in attempt.answers]
    topic_perf = _compute_topic_performance(all_answers)
    weak_topics = [tp for tp in topic_perf if tp.is_weak]

    ll_theory_ready = bool(mock_passed and avg_score >= 60.0)

    return TheoryProgressRead(
        student_id=student_id,
        total_attempts=len(attempts),
        graded_attempts=len(graded),
        passed_attempts=len(passed),
        quizzes_completed=quizzes,
        practice_exams_completed=practice,
        mock_tests_completed=len(mocks),
        average_score_pct=avg_score,
        best_score_pct=best_score,
        latest_score_pct=latest_score,
        best_mock_test_score_pct=best_mock,
        mock_test_passed=mock_passed,
        ll_theory_ready=ll_theory_ready,
        weak_topics=weak_topics,
        topic_performance=topic_perf,
        recent_attempts=[_to_attempt_summary(a) for a in graded[:5]],
    )
