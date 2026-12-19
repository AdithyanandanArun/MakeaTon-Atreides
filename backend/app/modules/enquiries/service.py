"""Coordinate lead persistence, reminders and reuse of student profiles."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.modules.enquiries.models import Enquiry, utc_now
from app.modules.enquiries.schemas import EnquiryCreate, EnquiryUpdate


class EnquiryNotFound(Exception):
    """The requested enquiry does not exist."""


class EnquiryConflict(Exception):
    """The enquiry is not in a state that permits this operation."""


def create_enquiry(db: Session, payload: EnquiryCreate, created_by_id: int) -> Enquiry:
    enquiry = Enquiry(**payload.model_dump(), created_by_id=created_by_id)
    db.add(enquiry)
    db.commit()
    db.refresh(enquiry)
    return enquiry


def get_enquiry(db: Session, enquiry_id: int) -> Enquiry:
    enquiry = db.get(Enquiry, enquiry_id)
    if enquiry is None:
        raise EnquiryNotFound
    return enquiry


def list_enquiries(
    db: Session,
    *,
    offset: int,
    limit: int,
    status: str | None = None,
    source: str | None = None,
    search: str | None = None,
    due_before: datetime | None = None,
) -> tuple[list[Enquiry], int]:
    query = select(Enquiry)
    count_query = select(func.count()).select_from(Enquiry)
    if status:
        query = query.where(Enquiry.status == status)
        count_query = count_query.where(Enquiry.status == status)
    if source:
        query = query.where(Enquiry.source == source)
        count_query = count_query.where(Enquiry.source == source)
    if search:
        pattern = f"%{search.strip()}%"
        predicate = or_(Enquiry.name.ilike(pattern), Enquiry.phone.ilike(pattern), Enquiry.email.ilike(pattern))
        query = query.where(predicate)
        count_query = count_query.where(predicate)
    if due_before:
        predicate = (Enquiry.status == "open") & (Enquiry.follow_up_at.is_not(None)) & (Enquiry.follow_up_at <= due_before)
        query = query.where(predicate)
        count_query = count_query.where(predicate)
    total = db.scalar(count_query) or 0
    if due_before:
        query = query.order_by(Enquiry.follow_up_at.asc(), Enquiry.id.asc())
    else:
        query = query.order_by(Enquiry.created_at.desc(), Enquiry.id.desc())
    rows = db.scalars(query.offset(offset).limit(limit)).all()
    return rows, total


def update_enquiry(db: Session, enquiry_id: int, payload: EnquiryUpdate) -> Enquiry:
    enquiry = get_enquiry(db, enquiry_id)
    if enquiry.status == "converted":
        raise EnquiryConflict("Converted enquiries are read-only.")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(enquiry, field, value)
    enquiry.updated_at = utc_now()
    db.commit()
    db.refresh(enquiry)
    return enquiry


def convert_enquiry(db: Session, enquiry_id: int, kind: str) -> Enquiry:
    enquiry = get_enquiry(db, enquiry_id)
    if enquiry.status != "open":
        raise EnquiryConflict("Only open enquiries can be converted.")
    # Student conversion owns profile matching and only flushes. This transaction
    # commits the new/reused profile together with the lead's conversion record.
    from app.modules.students.service import convert

    try:
        student = convert(db, enquiry.name, enquiry.phone, kind)
        enquiry.status = "converted"
        enquiry.converted_student_id = student.id
        enquiry.converted_kind = kind
        enquiry.converted_at = utc_now()
        enquiry.follow_up_at = None
        enquiry.updated_at = utc_now()
        db.commit()
    except Exception:
        db.rollback()
        raise
    db.refresh(enquiry)
    return enquiry


def conversion_report(db: Session) -> dict:
    converted_expr = func.sum(case((Enquiry.status == "converted", 1), else_=0))
    rows = db.execute(
        select(Enquiry.source, func.count(Enquiry.id), converted_expr)
        .group_by(Enquiry.source)
        .order_by(Enquiry.source.asc())
    ).all()
    total = sum(row[1] for row in rows)
    converted = sum(row[2] or 0 for row in rows)
    by_source = [
        {
            "source": source,
            "total": count,
            "converted": converted_count or 0,
            "conversion_rate": (converted_count or 0) / count if count else 0.0,
        }
        for source, count, converted_count in rows
    ]
    return {
        "total": total,
        "converted": converted,
        "conversion_rate": converted / total if total else 0.0,
        "by_source": by_source,
    }


def reminder_cutoff(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc) + timedelta(days=1)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Reminder cutoff must include a timezone.")
    return value
