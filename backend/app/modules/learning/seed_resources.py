"""Safe, repeatable, explicit CLI importer for the curated FirstGear learning catalog.

Usage:
    python -m app.modules.learning.seed_resources --dry-run
    python -m app.modules.learning.seed_resources
    python -m app.modules.learning.seed_resources --course-ids 1,2

Never executes on app startup, deployment or Alembic migrations.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import json
import sys
import urllib.request

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import SessionLocal
from app.modules.courses.models import Course
from app.modules.learning.catalog_data import (
    CURATED_EXAMS,
    CURATED_QUESTIONS,
    CURATED_RESOURCES,
)
from app.modules.learning.models import (
    LearningExam,
    LearningExamQuestion,
    LearningQuestion,
    LearningResource,
    LearningResourceAssignment,
)
from app.modules.learning.schemas import (
    AssignmentTargetType,
    ExamCreate,
    QuestionCreate,
    ResourceCreate,
    ResourceType,
    VehicleCategory,
)
from app.modules.learning.service import extract_youtube_video_id


@dataclass
class SeedReport:
    dry_run: bool
    resources_inserted: list[str] = field(default_factory=list)
    resources_skipped: list[str] = field(default_factory=list)
    questions_inserted: list[str] = field(default_factory=list)
    questions_skipped: list[str] = field(default_factory=list)
    exams_inserted: list[str] = field(default_factory=list)
    exams_skipped: list[str] = field(default_factory=list)
    assignments_inserted: list[tuple[str, str]] = field(default_factory=list)
    assignments_skipped: list[tuple[str, str]] = field(default_factory=list)
    missing_courses: list[int] = field(default_factory=list)
    validation_errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.validation_errors


def _validate_catalog(
    resources: tuple[dict[str, object], ...],
    questions: tuple[dict[str, object], ...],
    exams: tuple[dict[str, object], ...],
) -> tuple[
    list[tuple[str, ResourceCreate, str | None]],
    list[tuple[str, QuestionCreate]],
    list[tuple[str, ExamCreate]],
    list[str],
]:
    errors: list[str] = []
    parsed_resources: list[tuple[str, ResourceCreate, str | None]] = []
    parsed_questions: list[tuple[str, QuestionCreate]] = []
    parsed_exams: list[tuple[str, ExamCreate]] = []

    seen_res_ids: set[str] = set()
    for entry in resources:
        res_id = str(entry.get("id", "")).strip()
        if not res_id or len(res_id) > 36:
            errors.append(f"Resource has invalid id: {res_id!r}")
            continue
        if res_id in seen_res_ids:
            errors.append(f"Duplicate catalog resource id: {res_id}")
            continue
        seen_res_ids.add(res_id)
        try:
            payload = ResourceCreate(**{k: v for k, v in entry.items() if k != "id"})
            yt_id: str | None = None
            if payload.resource_type == ResourceType.YOUTUBE or payload.youtube_url:
                assert payload.youtube_url is not None
                yt_id = extract_youtube_video_id(payload.youtube_url)
            parsed_resources.append((res_id, payload, yt_id))
        except (ValidationError, HTTPException) as exc:
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            errors.append(f"Resource {res_id}: {detail}")

    seen_q_ids: set[str] = set()
    for entry in questions:
        q_id = str(entry.get("id", "")).strip()
        if not q_id or len(q_id) > 36:
            errors.append(f"Question has invalid id: {q_id!r}")
            continue
        if q_id in seen_q_ids:
            errors.append(f"Duplicate catalog question id: {q_id}")
            continue
        seen_q_ids.add(q_id)
        try:
            payload = QuestionCreate(**{k: v for k, v in entry.items() if k != "id"})
            parsed_questions.append((q_id, payload))
        except ValidationError as exc:
            errors.append(f"Question {q_id}: {exc}")

    seen_exam_ids: set[str] = set()
    for entry in exams:
        e_id = str(entry.get("id", "")).strip()
        if not e_id or len(e_id) > 36:
            errors.append(f"Exam has invalid id: {e_id!r}")
            continue
        if e_id in seen_exam_ids:
            errors.append(f"Duplicate catalog exam id: {e_id}")
            continue
        seen_exam_ids.add(e_id)
        try:
            payload = ExamCreate(**{k: v for k, v in entry.items() if k != "id"})
            unknown_qs = [qid for qid in payload.question_ids if qid not in seen_q_ids]
            if unknown_qs:
                errors.append(f"Exam {e_id} references unknown catalog question_ids: {unknown_qs}")
                continue
            parsed_exams.append((e_id, payload))
        except ValidationError as exc:
            errors.append(f"Exam {e_id}: {exc}")

    return parsed_resources, parsed_questions, parsed_exams, errors


def _course_matches_resource(course_category: str, resource_category: str) -> bool:
    normalized_course = "both" if course_category == "combined" else course_category
    if normalized_course == VehicleCategory.BOTH.value:
        return True
    if resource_category == VehicleCategory.BOTH.value:
        return True
    return normalized_course == resource_category


def seed_curated_catalog(
    db: Session,
    *,
    dry_run: bool = False,
    course_ids: list[int] | None = None,
    actor_id: str = "curated-catalog-cli",
    resources: tuple[dict[str, object], ...] = CURATED_RESOURCES,
    questions: tuple[dict[str, object], ...] = CURATED_QUESTIONS,
    exams: tuple[dict[str, object], ...] = CURATED_EXAMS,
) -> SeedReport:
    """Validate and idempotently import curated resources, questions, exams and optional course assignments.

    Existing records matching stable catalog IDs are NEVER overwritten so staff edits,
    archived resources, completions, assignments, exam order and attempts are preserved.
    Any write failure rolls back the entire transaction.
    """
    report = SeedReport(dry_run=dry_run)
    parsed_resources, parsed_questions, parsed_exams, errors = _validate_catalog(
        resources, questions, exams
    )
    if errors:
        report.validation_errors.extend(errors)
        return report

    existing_res_map = {
        row.id: row
        for row in db.scalars(
            select(LearningResource).where(
                LearningResource.id.in_([rid for rid, _, _ in parsed_resources])
            )
        ).all()
    }
    existing_q_ids = set(
        db.scalars(
            select(LearningQuestion.id).where(
                LearningQuestion.id.in_([qid for qid, _ in parsed_questions])
            )
        ).all()
    )
    existing_exam_ids = set(
        db.scalars(
            select(LearningExam.id).where(
                LearningExam.id.in_([eid for eid, _ in parsed_exams])
            )
        ).all()
    )

    try:
        # 1. Resources
        assignable_resources: list[tuple[str, str]] = []  # (resource_id, vehicle_category)
        for res_id, payload, yt_id in parsed_resources:
            existing = existing_res_map.get(res_id)
            if existing is not None:
                report.resources_skipped.append(res_id)
                if not existing.is_archived and existing.is_published:
                    assignable_resources.append((existing.id, existing.vehicle_category))
                continue

            report.resources_inserted.append(res_id)
            if payload.is_published:
                assignable_resources.append((res_id, payload.vehicle_category.value))

            if not dry_run:
                db.add(
                    LearningResource(
                        id=res_id,
                        title=payload.title.strip(),
                        description=payload.description.strip(),
                        resource_type=payload.resource_type.value,
                        vehicle_category=payload.vehicle_category.value,
                        topic=payload.topic.strip().lower(),
                        youtube_url=payload.youtube_url.strip() if payload.youtube_url else None,
                        youtube_video_id=yt_id,
                        content_body=payload.content_body.strip() if payload.content_body else None,
                        road_sign_code=payload.road_sign_code.strip() if payload.road_sign_code else None,
                        road_sign_category=(
                            payload.road_sign_category.strip().lower()
                            if payload.road_sign_category
                            else None
                        ),
                        journey_stage=payload.journey_stage.value if payload.journey_stage else None,
                        language=payload.language.strip().lower(),
                        source_publisher=payload.source_publisher.strip() if payload.source_publisher else None,
                        source_url=payload.source_url.strip() if payload.source_url else None,
                        verified_at=payload.verified_at,
                        estimated_minutes=payload.estimated_minutes,
                        is_published=payload.is_published,
                        created_by=actor_id,
                    )
                )

        # 2. Questions
        for q_id, payload in parsed_questions:
            if q_id in existing_q_ids:
                report.questions_skipped.append(q_id)
                continue
            report.questions_inserted.append(q_id)
            if not dry_run:
                db.add(
                    LearningQuestion(
                        id=q_id,
                        question_type=payload.question_type.value,
                        prompt=payload.prompt.strip(),
                        options=[opt.strip() for opt in payload.options],
                        correct_option_index=payload.correct_option_index,
                        explanation=payload.explanation.strip(),
                        topic=payload.topic.strip().lower(),
                        vehicle_category=payload.vehicle_category.value,
                        difficulty=payload.difficulty.value,
                        road_sign_code=payload.road_sign_code.strip() if payload.road_sign_code else None,
                        road_sign_image_url=(
                            payload.road_sign_image_url.strip() if payload.road_sign_image_url else None
                        ),
                        source_publisher=payload.source_publisher.strip() if payload.source_publisher else None,
                        source_url=payload.source_url.strip() if payload.source_url else None,
                        created_by=actor_id,
                    )
                )

        if not dry_run:
            db.flush()

        # 3. Exams (only insert when exam does not exist; never alter existing exam question order)
        for e_id, payload in parsed_exams:
            if e_id in existing_exam_ids:
                report.exams_skipped.append(e_id)
                continue
            report.exams_inserted.append(e_id)
            if not dry_run:
                exam = LearningExam(
                    id=e_id,
                    title=payload.title.strip(),
                    description=payload.description.strip(),
                    exam_type=payload.exam_type.value,
                    vehicle_category=payload.vehicle_category.value,
                    time_limit_minutes=payload.time_limit_minutes,
                    pass_score_pct=payload.pass_score_pct,
                    is_published=payload.is_published,
                    created_by=actor_id,
                )
                for position, qid in enumerate(payload.question_ids, start=1):
                    exam.exam_questions.append(LearningExamQuestion(question_id=qid, position=position))
                db.add(exam)

        # 4. Explicit opt-in course assignments (never create courses; verify category & deduplicate)
        if course_ids:
            unique_course_ids = list(dict.fromkeys(course_ids))
            courses_by_id = {
                c.id: c
                for c in db.scalars(select(Course).where(Course.id.in_(unique_course_ids))).all()
            }
            existing_pairs = set(
                db.execute(
                    select(
                        LearningResourceAssignment.resource_id,
                        LearningResourceAssignment.course_id,
                    ).where(
                        LearningResourceAssignment.target_type == AssignmentTargetType.COURSE.value,
                        LearningResourceAssignment.course_id.in_([str(cid) for cid in unique_course_ids]),
                    )
                ).all()
            )
            for cid in unique_course_ids:
                course = courses_by_id.get(cid)
                if course is None:
                    report.missing_courses.append(cid)
                    continue
                course_key = str(course.id)
                for res_id, res_cat in assignable_resources:
                    if not _course_matches_resource(course.category, res_cat):
                        continue
                    pair = (res_id, course_key)
                    if pair in existing_pairs:
                        report.assignments_skipped.append(pair)
                        continue
                    existing_pairs.add(pair)
                    report.assignments_inserted.append(pair)
                    if not dry_run:
                        db.add(
                            LearningResourceAssignment(
                                resource_id=res_id,
                                target_type=AssignmentTargetType.COURSE.value,
                                course_id=course_key,
                                notes=f"Curated starter pack for {course.name}",
                                assigned_by=actor_id,
                            )
                        )

        if not dry_run:
            db.commit()
    except Exception:
        db.rollback()
        raise

    return report


def verify_youtube_catalog_playback() -> list[dict[str, object]]:
    """Opt-in manual verifier checking oEmbed metadata and youtube-nocookie iframe availability."""
    results: list[dict[str, object]] = []
    for entry in CURATED_RESOURCES:
        if entry.get("resource_type") != "youtube":
            continue
        url = str(entry["youtube_url"])
        vid = extract_youtube_video_id(url)
        status_label = "ok"
        detail = ""
        try:
            oembed = f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={vid}&format=json"
            with urllib.request.urlopen(
                urllib.request.Request(oembed, headers={"User-Agent": "Mozilla/5.0"}), timeout=10
            ) as resp:
                meta = json.loads(resp.read().decode("utf-8"))
                detail = f"{meta.get('author_name')} — {meta.get('title')}"
            embed = f"https://www.youtube-nocookie.com/embed/{vid}"
            with urllib.request.urlopen(
                urllib.request.Request(
                    embed, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://firstgear.local/"}
                ),
                timeout=10,
            ) as eresp:
                html = eresp.read().decode("utf-8", errors="ignore")
            if "UNPLAYABLE" in html or "Video unavailable" in html or '"playableInEmbed":false' in html:
                status_label = "embed_blocked"
        except Exception as exc:
            status_label = "error"
            detail = str(exc)
        results.append({"id": entry["id"], "video_id": vid, "status": status_label, "detail": detail})
    return results


def _parse_course_ids(raw: str | None) -> list[int]:
    if not raw:
        return []
    parsed: list[int] = []
    for chunk in raw.split(","):
        token = chunk.strip()
        if not token:
            continue
        parsed.append(int(token))
    return parsed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Idempotently seed curated FirstGear learning resources, questions and exams."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate catalog and report proposed inserts/skips without modifying the database.",
    )
    parser.add_argument(
        "--course-ids",
        default=None,
        help="Comma-separated existing Course IDs (e.g. 1,2) to assign matching starter packs to.",
    )
    parser.add_argument(
        "--actor",
        default="curated-catalog-cli",
        help="Audit/creator identifier recorded on newly inserted catalog rows.",
    )
    parser.add_argument(
        "--verify-youtube",
        action="store_true",
        help="Opt-in live check of YouTube oEmbed and privacy-enhanced iframe availability.",
    )
    args = parser.parse_args(argv)

    if args.verify_youtube:
        checks = verify_youtube_catalog_playback()
        failed = [c for c in checks if c["status"] != "ok"]
        for c in checks:
            print(f"[{c['status']}] {c['id']} ({c['video_id']}): {c['detail']}")
        if failed:
            print(f"YouTube verification failed for {len(failed)} video(s).", file=sys.stderr)
            return 1

    try:
        course_ids = _parse_course_ids(args.course_ids)
    except ValueError:
        print("Error: --course-ids must be a comma-separated list of integer course IDs.", file=sys.stderr)
        return 2

    with SessionLocal() as db:
        report = seed_curated_catalog(
            db,
            dry_run=args.dry_run,
            course_ids=course_ids or None,
            actor_id=args.actor,
        )

    mode = "DRY RUN" if report.dry_run else "APPLIED"
    print(f"=== Curated Learning Catalog Seed ({mode}) ===")
    print(
        f"Resources:   +{len(report.resources_inserted)} inserted, {len(report.resources_skipped)} skipped"
    )
    print(
        f"Questions:   +{len(report.questions_inserted)} inserted, {len(report.questions_skipped)} skipped"
    )
    print(f"Exams:       +{len(report.exams_inserted)} inserted, {len(report.exams_skipped)} skipped")
    if course_ids:
        print(
            f"Assignments: +{len(report.assignments_inserted)} inserted, {len(report.assignments_skipped)} skipped"
        )
        if report.missing_courses:
            print(f"Missing courses skipped: {report.missing_courses}")
    if report.validation_errors:
        print("Validation errors:", file=sys.stderr)
        for err in report.validation_errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
