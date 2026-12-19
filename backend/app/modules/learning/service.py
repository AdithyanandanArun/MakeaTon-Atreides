"""Manage learning resources, PDFs, student/course assignments and deduplicated completions."""
from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.contracts import Page
from app.api.learning import (
    STAFF_ROLES,
    AuthenticatedUser,
    UserRole,
    assert_student_self_or_staff,
)
from app.core.config import get_settings
from app.core.pagination import Pagination
from app.modules.courses.models import CourseEnrolment
from app.modules.learning.models import (
    LearningCourseEnrolment,
    LearningExam,
    LearningResource,
    LearningResourceAssignment,
    LearningResourceCompletion,
)
from app.modules.learning.schemas import (
    AssignmentCreate,
    AssignmentRead,
    AssignmentSource,
    AssignmentTargets,
    AssignmentTargetType,
    BatchAssignment,
    CompletionRead,
    CompletionStatus,
    CompletionUpdate,
    EnrolmentRead,
    EnrolmentStatus,
    EnrolmentSyncRequest,
    LearningCompletionSummary,
    ResourceCreate,
    ResourceRead,
    ResourceType,
    ResourceUpdate,
    StudentAssignedResourceRead,
    VehicleCategory,
)
from app.modules.notifications.service import notify_student
from app.modules.scheduling.models import Booking
from app.modules.students.models import Registration, Student

MAX_PDF_BYTES = 15 * 1024 * 1024  # 15 MiB
_YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def _utcnow() -> datetime:
    return datetime.now(UTC)


def extract_youtube_video_id(url: str) -> str:
    """Validate a YouTube URL and return its canonical 11-character video ID."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in {"http", "https"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="YouTube URL must use http or https.",
        )

    host = (parsed.hostname or "").lower()
    video_id: str | None = None

    if host in {"youtu.be", "www.youtu.be"}:
        segments = [seg for seg in parsed.path.split("/") if seg]
        video_id = segments[0] if segments else None
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtube-nocookie.com", "www.youtube-nocookie.com"}:
        if parsed.path == "/watch":
            video_id = parse_qs(parsed.query).get("v", [None])[0]
        else:
            segments = [seg for seg in parsed.path.split("/") if seg]
            if len(segments) >= 2 and segments[0] in {"embed", "shorts", "v"}:
                video_id = segments[1]

    if not video_id or not _YOUTUBE_ID_RE.match(video_id):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Provide a valid YouTube video URL.",
        )
    return video_id


def to_resource_read(resource: LearningResource) -> ResourceRead:
    return ResourceRead(
        id=resource.id,
        exam_id=resource.exam_id,
        title=resource.title,
        description=resource.description,
        resource_type=ResourceType(resource.resource_type),
        vehicle_category=VehicleCategory(resource.vehicle_category),
        topic=resource.topic,
        youtube_url=resource.youtube_url,
        youtube_video_id=resource.youtube_video_id,
        pdf_filename=resource.pdf_filename,
        pdf_content_type=resource.pdf_content_type,
        pdf_size_bytes=resource.pdf_size_bytes,
        has_pdf=bool(resource.pdf_storage_key),
        content_body=resource.content_body,
        road_sign_code=resource.road_sign_code,
        road_sign_category=resource.road_sign_category,
        estimated_minutes=resource.estimated_minutes,
        is_published=resource.is_published,
        is_archived=resource.is_archived,
        created_by=resource.created_by,
        created_at=resource.created_at,
        updated_at=resource.updated_at,
    )


def create_resource(db: Session, payload: ResourceCreate, actor: AuthenticatedUser) -> ResourceRead:
    youtube_video_id: str | None = None
    youtube_url: str | None = payload.youtube_url.strip() if payload.youtube_url else None
    if payload.resource_type == ResourceType.YOUTUBE:
        assert youtube_url is not None
        youtube_video_id = extract_youtube_video_id(youtube_url)
    elif youtube_url:
        youtube_video_id = extract_youtube_video_id(youtube_url)

    resource = LearningResource(
        title=payload.title.strip(),
        description=payload.description.strip(),
        resource_type=payload.resource_type.value,
        vehicle_category=payload.vehicle_category.value,
        topic=payload.topic.strip().lower(),
        youtube_url=youtube_url,
        youtube_video_id=youtube_video_id,
        content_body=payload.content_body.strip() if payload.content_body else None,
        road_sign_code=payload.road_sign_code.strip() if payload.road_sign_code else None,
        road_sign_category=payload.road_sign_category.strip().lower() if payload.road_sign_category else None,
        estimated_minutes=payload.estimated_minutes,
        is_published=payload.is_published,
        created_by=actor.user_id,
    )
    db.add(resource)
    db.commit()
    db.refresh(resource)
    return to_resource_read(resource)


def get_resource_or_404(db: Session, resource_id: str) -> LearningResource:
    resource = db.get(LearningResource, resource_id)
    if resource is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Learning resource not found.")
    return resource


def get_resource(db: Session, resource_id: str, actor: AuthenticatedUser) -> ResourceRead:
    resource = get_resource_or_404(db, resource_id)
    if actor.role not in STAFF_ROLES and (resource.is_archived or not resource.is_published):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Learning resource not found.")
    return to_resource_read(resource)


def list_resources(
    db: Session,
    actor: AuthenticatedUser,
    pagination: Pagination,
    *,
    resource_type: ResourceType | None = None,
    vehicle_category: VehicleCategory | None = None,
    topic: str | None = None,
    search: str | None = None,
    include_archived: bool = False,
) -> Page[ResourceRead]:
    conditions = []
    if actor.role not in STAFF_ROLES:
        conditions.append(LearningResource.is_archived.is_(False))
        conditions.append(LearningResource.is_published.is_(True))
    elif not include_archived:
        conditions.append(LearningResource.is_archived.is_(False))

    if resource_type is not None:
        conditions.append(LearningResource.resource_type == resource_type.value)
    if vehicle_category is not None:
        if vehicle_category == VehicleCategory.BOTH:
            conditions.append(LearningResource.vehicle_category == VehicleCategory.BOTH.value)
        else:
            conditions.append(
                LearningResource.vehicle_category.in_([vehicle_category.value, VehicleCategory.BOTH.value])
            )
    if topic:
        conditions.append(LearningResource.topic == topic.strip().lower())
    if search:
        pattern = f"%{search.strip()}%"
        conditions.append(
            or_(
                LearningResource.title.ilike(pattern),
                LearningResource.description.ilike(pattern),
                LearningResource.topic.ilike(pattern),
                LearningResource.road_sign_code.ilike(pattern),
            )
        )

    where_clause = and_(*conditions) if conditions else True
    total = db.scalar(select(func.count()).select_from(LearningResource).where(where_clause)) or 0
    rows = db.scalars(
        select(LearningResource)
        .where(where_clause)
        .order_by(LearningResource.created_at.desc(), LearningResource.id.asc())
        .offset(pagination.offset)
        .limit(pagination.page_size)
    ).all()
    return Page(
        items=[to_resource_read(r) for r in rows],
        page=pagination.page,
        page_size=pagination.page_size,
        total=int(total),
    )


def update_resource(
    db: Session, resource_id: str, payload: ResourceUpdate
) -> ResourceRead:
    resource = get_resource_or_404(db, resource_id)
    updates = payload.model_dump(exclude_unset=True)

    if "youtube_url" in updates:
        raw_url = updates["youtube_url"]
        if raw_url:
            resource.youtube_url = raw_url.strip()
            resource.youtube_video_id = extract_youtube_video_id(resource.youtube_url)
        else:
            if resource.resource_type == ResourceType.YOUTUBE.value:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="youtube_url cannot be cleared on a youtube resource.",
                )
            resource.youtube_url = None
            resource.youtube_video_id = None
        updates.pop("youtube_url")

    for field in ("title", "description", "content_body", "road_sign_code"):
        if field in updates and updates[field] is not None:
            updates[field] = updates[field].strip()

    if "topic" in updates and updates["topic"] is not None:
        updates["topic"] = updates["topic"].strip().lower()
    if "road_sign_category" in updates and updates["road_sign_category"] is not None:
        updates["road_sign_category"] = updates["road_sign_category"].strip().lower()
    if "vehicle_category" in updates and updates["vehicle_category"] is not None:
        updates["vehicle_category"] = updates["vehicle_category"].value

    for key, value in updates.items():
        setattr(resource, key, value)

    resource.updated_at = _utcnow()
    db.commit()
    db.refresh(resource)
    return to_resource_read(resource)


def archive_resource(db: Session, resource_id: str) -> ResourceRead:
    resource = get_resource_or_404(db, resource_id)
    resource.is_archived = True
    resource.is_published = False
    resource.updated_at = _utcnow()
    db.commit()
    db.refresh(resource)
    return to_resource_read(resource)


def _pdf_storage_dir() -> Path:
    directory = get_settings().upload_dir / "learning_pdfs"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def attach_resource_pdf(
    db: Session,
    resource_id: str,
    *,
    filename: str | None,
    content_type: str | None,
    file_bytes: bytes,
) -> ResourceRead:
    resource = get_resource_or_404(db, resource_id)
    if not file_bytes:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Uploaded file is empty.")
    if len(file_bytes) > MAX_PDF_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="PDF file exceeds the 15 MB limit.",
        )

    safe_name = Path(filename or "resource.pdf").name
    is_pdf_mime = (content_type or "").lower() in {"application/pdf", "application/x-pdf", "application/octet-stream", ""}
    if not safe_name.lower().endswith(".pdf") or not is_pdf_mime or not file_bytes.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Only valid PDF documents are accepted.",
        )

    storage_dir = _pdf_storage_dir()
    old_key = resource.pdf_storage_key
    new_key = f"{resource.id}_{uuid4().hex}.pdf"
    target_path = storage_dir / new_key
    target_path.write_bytes(file_bytes)

    resource.pdf_storage_key = new_key
    resource.pdf_filename = safe_name[:255]
    resource.pdf_content_type = "application/pdf"
    resource.pdf_size_bytes = len(file_bytes)
    resource.updated_at = _utcnow()
    db.commit()
    db.refresh(resource)

    if old_key and old_key != new_key:
        old_path = storage_dir / Path(old_key).name
        if old_path.exists():
            old_path.unlink(missing_ok=True)

    return to_resource_read(resource)


def get_resource_pdf_file(
    db: Session, resource_id: str, actor: AuthenticatedUser
) -> tuple[Path, str, str]:
    resource = get_resource_or_404(db, resource_id)
    if actor.role not in STAFF_ROLES and (resource.is_archived or not resource.is_published):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Learning resource not found.")
    if not resource.pdf_storage_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No PDF attached to this resource.")

    path = _pdf_storage_dir() / Path(resource.pdf_storage_key).name
    if not path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored PDF file is missing.")
    return path, resource.pdf_filename or "resource.pdf", resource.pdf_content_type or "application/pdf"


def sync_enrolment(db: Session, payload: EnrolmentSyncRequest) -> EnrolmentRead:
    existing = db.scalar(
        select(LearningCourseEnrolment).where(
            LearningCourseEnrolment.student_id == payload.student_id.strip(),
            LearningCourseEnrolment.course_id == payload.course_id.strip(),
        )
    )
    if existing is not None:
        existing.vehicle_category = payload.vehicle_category.value
        existing.status = payload.status.value
        existing.updated_at = _utcnow()
        db.commit()
        db.refresh(existing)
        return EnrolmentRead.model_validate(existing)

    enrolment = LearningCourseEnrolment(
        student_id=payload.student_id.strip(),
        course_id=payload.course_id.strip(),
        vehicle_category=payload.vehicle_category.value,
        status=payload.status.value,
    )
    db.add(enrolment)
    db.commit()
    db.refresh(enrolment)
    return EnrolmentRead.model_validate(enrolment)


def list_enrolments(
    db: Session,
    *,
    student_id: str | None = None,
    course_id: str | None = None,
    status_filter: EnrolmentStatus | None = None,
    allowed: frozenset[str] | None = None,
) -> list[EnrolmentRead]:
    stmt = select(LearningCourseEnrolment)
    if allowed is not None:
        stmt = stmt.where(LearningCourseEnrolment.student_id.in_(allowed))
    if student_id:
        stmt = stmt.where(LearningCourseEnrolment.student_id == student_id.strip())
    if course_id:
        stmt = stmt.where(LearningCourseEnrolment.course_id == course_id.strip())
    if status_filter:
        stmt = stmt.where(LearningCourseEnrolment.status == status_filter.value)
    stmt = stmt.order_by(LearningCourseEnrolment.enrolled_at.desc())
    return [EnrolmentRead.model_validate(row) for row in db.scalars(stmt).all()]


def get_active_student_course_ids(db: Session, student_id: str) -> list[str]:
    rows = db.scalars(
        select(LearningCourseEnrolment.course_id).where(
            LearningCourseEnrolment.student_id == student_id,
            LearningCourseEnrolment.status == EnrolmentStatus.ACTIVE.value,
        )
    ).all()
    course_ids = set(rows)
    if student_id.isdecimal() and len(student_id) < 11:
        course_ids.update(str(cid) for cid in db.scalars(select(Registration.course_id).where(
            Registration.student_id == int(student_id), Registration.status == "approved",
            Registration.course_id.is_not(None),
        )))
        course_ids.update(str(cid) for cid in db.scalars(select(CourseEnrolment.course_id).where(
            CourseEnrolment.student_id == int(student_id), CourseEnrolment.status == "active",
        )))
    return sorted(course_ids)


def assign_exam(db: Session, exam_id: str, payload: AssignmentTargets, actor: AuthenticatedUser):
    exam = db.get(LearningExam, exam_id, with_for_update=True)
    if not exam or not exam.is_published or exam.is_archived:
        raise HTTPException(409, "Select an available, published exam.")
    resource = db.scalar(select(LearningResource).filter_by(exam_id=exam_id))
    if resource is None:
        resource = LearningResource(
            exam_id=exam_id, title=exam.title, description=exam.description, topic="assessment",
            resource_type="theory_lesson", vehicle_category=exam.vehicle_category,
            estimated_minutes=exam.time_limit_minutes, created_by=actor.user_id,
            content_body="Pass this assessment to complete the assignment.",
        )
        db.add(resource)
        db.flush()
    return batch_assign(db, BatchAssignment(resource_id=resource.id, **payload.model_dump()), actor)


def batch_assign(db: Session, payload: BatchAssignment, actor: AuthenticatedUser) -> list[AssignmentRead]:
    targets = {student_id: [] for student_id in payload.student_ids}
    if payload.booking_ids:
        ids = set(payload.booking_ids)
        sessions = db.scalars(select(Booking).where(
            Booking.id.in_(ids), Booking.student_id.is_not(None), Booking.status != "cancelled"
        ).with_for_update()).all()
        if len(sessions) != len(ids):
            raise HTTPException(409, "Select valid lessons with a student.")
        for booking in sessions:
            if actor.role == UserRole.INSTRUCTOR and str(booking.instructor_id) != actor.user_id:
                raise HTTPException(403, "Select only your lessons.")
            targets.setdefault(booking.student_id, []).append(booking.id)
    if not targets:
        raise HTTPException(422, "Select a learner or lesson.")
    for student_id in targets:
        assert_student_self_or_staff(actor, str(student_id))
    if set(db.scalars(select(Student.id).where(Student.id.in_(targets.keys())))) != set(targets):
        raise HTTPException(404, "Unknown learner in assignment.")
    assignments = [
        create_assignment(db, AssignmentCreate(
            resource_id=payload.resource_id, target_type="student", student_id=str(student_id),
            due_at=payload.due_at, notes=payload.notes,
        ), actor, booking_ids=sorted(booking_ids), commit=False)
        for student_id, booking_ids in sorted(targets.items())
    ]
    db.commit()
    return assignments


def _course_recipients(db: Session, course_id: str) -> set[str]:
    recipients = set(db.scalars(select(LearningCourseEnrolment.student_id).filter_by(
        course_id=course_id, status=EnrolmentStatus.ACTIVE.value,
    )))
    if re.fullmatch(r"[1-9][0-9]{0,9}", course_id):
        for model, required_status in ((Registration, "approved"), (CourseEnrolment, "active")):
            recipients.update(str(uid) for uid in db.scalars(
                select(model.student_id).filter_by(course_id=int(course_id), status=required_status)
            ))
    return recipients


def create_assignment(
    db: Session, payload: AssignmentCreate, actor: AuthenticatedUser, *,
    booking_ids: list[int] | None = None, commit: bool = True,
) -> AssignmentRead:
    resource = get_resource_or_404(db, payload.resource_id)
    if resource.is_archived:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Archived learning resources cannot be assigned.",
        )

    student_id = payload.student_id.strip() if payload.student_id else None
    course_id = payload.course_id.strip() if payload.course_id else None

    if payload.target_type == AssignmentTargetType.STUDENT:
        assert_student_self_or_staff(actor, student_id)
        existing = db.scalar(
            select(LearningResourceAssignment).where(
                LearningResourceAssignment.resource_id == resource.id,
                LearningResourceAssignment.student_id == student_id,
            )
        )
    else:
        existing = db.scalar(
            select(LearningResourceAssignment).where(
                LearningResourceAssignment.resource_id == resource.id,
                LearningResourceAssignment.course_id == course_id,
            )
        )

    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This resource is already assigned to the specified target.",
        )

    assignment = LearningResourceAssignment(
        booking_ids=booking_ids,
        resource_id=resource.id,
        target_type=payload.target_type.value,
        student_id=student_id,
        course_id=course_id,
        due_at=payload.due_at,
        notes=payload.notes.strip() if payload.notes else None,
        assigned_by=actor.user_id,
    )
    recipients = {student_id} if student_id else _course_recipients(db, course_id)
    for recipient in recipients:
        notify_student(db, recipient, "resource_assignment", "Learning material assigned", resource.title + ".")
    db.add(assignment)
    try:
        db.flush()
        if commit:
            db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This resource is already assigned to the specified target.",
        ) from exc
    db.refresh(assignment)
    return AssignmentRead.model_validate(assignment)


def list_assignments(
    db: Session,
    pagination: Pagination,
    *,
    resource_id: str | None = None,
    target_type: AssignmentTargetType | None = None,
    allowed: frozenset[str] | None = None,
    student_id: str | None = None,
    course_id: str | None = None,
) -> Page[AssignmentRead]:
    conditions = []
    if allowed is not None:
        conditions.append(or_(LearningResourceAssignment.student_id.in_(allowed),
                              LearningResourceAssignment.target_type == "course"))
    if resource_id:
        conditions.append(LearningResourceAssignment.resource_id == resource_id)
    if target_type:
        conditions.append(LearningResourceAssignment.target_type == target_type.value)
    if student_id:
        conditions.append(LearningResourceAssignment.student_id == student_id)
    if course_id:
        conditions.append(LearningResourceAssignment.course_id == course_id)

    where_clause = and_(*conditions) if conditions else True
    total = db.scalar(select(func.count()).select_from(LearningResourceAssignment).where(where_clause)) or 0
    rows = db.scalars(
        select(LearningResourceAssignment)
        .where(where_clause)
        .order_by(LearningResourceAssignment.created_at.desc(), LearningResourceAssignment.id.asc())
        .offset(pagination.offset)
        .limit(pagination.page_size)
    ).all()
    return Page(
        items=[AssignmentRead.model_validate(r) for r in rows],
        page=pagination.page,
        page_size=pagination.page_size,
        total=int(total),
    )


def delete_assignment(db: Session, assignment_id: str, actor: AuthenticatedUser) -> None:
    assignment = db.get(LearningResourceAssignment, assignment_id)
    if assignment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Assignment not found.")
    if assignment.student_id:
        assert_student_self_or_staff(actor, assignment.student_id)
    if actor.role == UserRole.INSTRUCTOR and assignment.assigned_by != actor.user_id:
        raise HTTPException(403, "Only the assigning instructor or office staff can withdraw this material.")
    db.delete(assignment)
    db.commit()


def _resolve_deduplicated_student_items(
    db: Session,
    student_id: str,
    *,
    extra_course_ids: list[str] | None = None,
) -> list[StudentAssignedResourceRead]:
    course_ids = set(get_active_student_course_ids(db, student_id))
    if extra_course_ids:
        course_ids.update(cid.strip() for cid in extra_course_ids if cid.strip())

    target_filter = LearningResourceAssignment.student_id == student_id
    if course_ids:
        target_filter = or_(
            target_filter,
            and_(
                LearningResourceAssignment.target_type == AssignmentTargetType.COURSE.value,
                LearningResourceAssignment.course_id.in_(sorted(course_ids)),
            ),
        )

    rows = db.execute(
        select(LearningResourceAssignment, LearningResource)
        .join(LearningResource, LearningResourceAssignment.resource_id == LearningResource.id)
        .where(
            target_filter,
            LearningResource.is_archived.is_(False),
            LearningResource.is_published.is_(True),
        )
        .order_by(LearningResourceAssignment.created_at.desc(), LearningResourceAssignment.id.asc())
    ).all()

    if not rows:
        return []

    grouped: dict[str, dict[str, object]] = {}
    for assignment, resource in rows:
        entry = grouped.get(resource.id)
        source = AssignmentSource(
            assignment_id=assignment.id,
            booking_ids=assignment.booking_ids,
            target_type=AssignmentTargetType(assignment.target_type),
            course_id=assignment.course_id,
            due_at=assignment.due_at,
            notes=assignment.notes,
            assigned_by=assignment.assigned_by,
        )
        if entry is None:
            grouped[resource.id] = {
                "resource": resource,
                "sources": [source],
                "due_at": assignment.due_at,
                "latest_assigned_at": assignment.created_at,
            }
        else:
            sources = entry["sources"]
            assert isinstance(sources, list)
            sources.append(source)
            current_due = entry["due_at"]
            if assignment.due_at is not None and (current_due is None or assignment.due_at < current_due):
                entry["due_at"] = assignment.due_at
            if assignment.created_at > entry["latest_assigned_at"]:
                entry["latest_assigned_at"] = assignment.created_at

    resource_ids = list(grouped.keys())
    completions_by_resource = {
        comp.resource_id: comp
        for comp in db.scalars(
            select(LearningResourceCompletion).where(
                LearningResourceCompletion.student_id == student_id,
                LearningResourceCompletion.resource_id.in_(resource_ids),
            )
        ).all()
    }

    items: list[tuple[datetime, StudentAssignedResourceRead]] = []
    for resource_id, entry in grouped.items():
        resource = entry["resource"]
        assert isinstance(resource, LearningResource)
        comp = completions_by_resource.get(resource_id)
        completion_read = (
            CompletionRead.model_validate(comp)
            if comp is not None
            else CompletionRead(
                student_id=student_id,
                resource_id=resource_id,
                status=CompletionStatus.NOT_STARTED,
                progress_percent=0,
            )
        )
        items.append(
            (
                entry["latest_assigned_at"],
                StudentAssignedResourceRead(
                    resource=to_resource_read(resource),
                    due_at=entry["due_at"],
                    assignment_sources=entry["sources"],
                    completion=completion_read,
                ),
            )
        )

    items.sort(key=lambda pair: (pair[1].completion.status == CompletionStatus.COMPLETED, pair[1].due_at is None, pair[1].due_at or datetime.max.replace(tzinfo=UTC), -pair[0].timestamp()))
    return [item for _, item in items]


def list_student_assigned_resources(
    db: Session,
    student_id: str,
    pagination: Pagination,
    *,
    resource_type: ResourceType | None = None,
    vehicle_category: VehicleCategory | None = None,
    completion_status: CompletionStatus | None = None,
    extra_course_ids: list[str] | None = None,
) -> Page[StudentAssignedResourceRead]:
    items = _resolve_deduplicated_student_items(db, student_id, extra_course_ids=extra_course_ids)
    if resource_type is not None:
        items = [item for item in items if item.resource.resource_type == resource_type]
    if vehicle_category is not None:
        if vehicle_category == VehicleCategory.BOTH:
            items = [item for item in items if item.resource.vehicle_category == VehicleCategory.BOTH]
        else:
            items = [
                item
                for item in items
                if item.resource.vehicle_category in {vehicle_category, VehicleCategory.BOTH}
            ]
    if completion_status is not None:
        items = [item for item in items if item.completion.status == completion_status]

    total = len(items)
    sliced = items[pagination.offset : pagination.offset + pagination.page_size]
    return Page(
        items=sliced,
        page=pagination.page,
        page_size=pagination.page_size,
        total=total,
    )


def get_student_learning_summary(
    db: Session,
    student_id: str,
    *,
    extra_course_ids: list[str] | None = None,
) -> LearningCompletionSummary:
    items = _resolve_deduplicated_student_items(db, student_id, extra_course_ids=extra_course_ids)
    total = len(items)
    completed = sum(1 for item in items if item.completion.status == CompletionStatus.COMPLETED)
    in_progress = sum(1 for item in items if item.completion.status == CompletionStatus.IN_PROGRESS)
    not_started = total - completed - in_progress
    rate = round((completed / total) * 100, 1) if total > 0 else 0.0
    return LearningCompletionSummary(
        student_id=student_id,
        total_assigned=total,
        completed_count=completed,
        in_progress_count=in_progress,
        not_started_count=not_started,
        completion_rate_pct=rate,
    )


def _is_resource_assigned_to_student(db: Session, student_id: str, resource_id: str) -> bool:
    course_ids = get_active_student_course_ids(db, student_id)
    target_filter = LearningResourceAssignment.student_id == student_id
    if course_ids:
        target_filter = or_(
            target_filter,
            and_(
                LearningResourceAssignment.target_type == AssignmentTargetType.COURSE.value,
                LearningResourceAssignment.course_id.in_(course_ids),
            ),
        )
    match = db.scalar(
        select(LearningResourceAssignment.id)
        .join(LearningResource, LearningResourceAssignment.resource_id == LearningResource.id)
        .where(
            LearningResourceAssignment.resource_id == resource_id,
            target_filter,
            LearningResource.is_archived.is_(False),
            LearningResource.is_published.is_(True),
        )
        .limit(1)
    )
    return match is not None


def upsert_completion(
    db: Session,
    *,
    student_id: str,
    resource_id: str,
    payload: CompletionUpdate,
    actor: AuthenticatedUser,
    graded: bool = False,
) -> CompletionRead:
    resource = get_resource_or_404(db, resource_id)
    if resource.is_archived:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot record completion for an archived resource.",
        )

    if actor.role not in STAFF_ROLES and not _is_resource_assigned_to_student(db, student_id, resource_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This resource is not assigned to you.",
        )

    if resource.exam_id and not graded:
        raise HTTPException(409, "Quiz progress is recorded automatically after grading.")
    status_value = payload.status
    progress = payload.progress_percent
    if status_value == CompletionStatus.COMPLETED:
        progress = 100
    elif status_value == CompletionStatus.NOT_STARTED:
        progress = 0
    else:
        if progress is None:
            progress = 50
        elif progress == 100:
            status_value = CompletionStatus.COMPLETED
        elif progress == 0:
            status_value = CompletionStatus.NOT_STARTED

    now = _utcnow()
    record = db.scalar(
        select(LearningResourceCompletion).where(
            LearningResourceCompletion.student_id == student_id,
            LearningResourceCompletion.resource_id == resource_id,
        )
    )

    if record is None:
        record = LearningResourceCompletion(
            student_id=student_id,
            resource_id=resource_id,
            status=status_value.value,
            progress_percent=progress,
            started_at=now if status_value != CompletionStatus.NOT_STARTED else None,
            completed_at=now if status_value == CompletionStatus.COMPLETED else None,
            updated_at=now,
        )
        db.add(record)
    else:
        record.status = status_value.value
        record.progress_percent = progress
        if status_value != CompletionStatus.NOT_STARTED and record.started_at is None:
            record.started_at = now
        if status_value == CompletionStatus.COMPLETED:
            if record.completed_at is None:
                record.completed_at = now
        else:
            record.completed_at = None
        record.updated_at = now

    if not graded:
        db.commit()
        db.refresh(record)
    return CompletionRead.model_validate(record)
