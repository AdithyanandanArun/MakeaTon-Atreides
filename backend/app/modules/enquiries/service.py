"""Coordinate lead persistence, reminders and reuse of student profiles."""

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from app.modules.enquiries.models import Enquiry, utc_now
from app.modules.enquiries.schemas import EnquiryCreate, EnquiryUpdate
from app.modules.identity.models import OperationsAccount


class EnquiryNotFound(Exception):
    """The requested enquiry does not exist."""


class EnquiryConflict(Exception):
    """The enquiry is not in a state that permits this operation."""


STAFF_ROLES = ("manager", "staff")


def _check_assignee(db: Session, assigned_to_id: int | None) -> None:
    """Only active staff can own a lead; a lead must never be assigned to a learner or guardian."""
    if assigned_to_id is None:
        return
    profile = db.get(OperationsAccount, assigned_to_id)
    if profile is None or not profile.active or profile.role not in STAFF_ROLES:
        raise HTTPException(422, "Assign the enquiry to an active staff member.")


def create_enquiry(db: Session, payload: EnquiryCreate, created_by_id: int) -> Enquiry:
    _check_assignee(db, payload.assigned_to_id)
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
    changes = payload.model_dump(exclude_unset=True)
    if "assigned_to_id" in changes:
        _check_assignee(db, changes["assigned_to_id"])
    for field, value in changes.items():
        setattr(enquiry, field, value)
    if "status" in changes:
        # Lost leads keep their reason; reopening clears the closure record.
        enquiry.closed_at = utc_now() if changes["status"] == "closed" else None
        if changes["status"] == "open":
            enquiry.closed_reason = None
    enquiry.updated_at = utc_now()
    db.commit()
    db.refresh(enquiry)
    return enquiry


def convert_enquiry(db: Session, enquiry_id: int, kind: str, student_id: int | None = None,
                    create_new: bool = False) -> Enquiry:
    enquiry = get_enquiry(db, enquiry_id)
    if enquiry.status != "open":
        raise EnquiryConflict("Only open enquiries can be converted.")
    # Student conversion owns profile matching and only flushes. This transaction
    # commits the new/reused profile together with the lead's conversion record.
    from app.modules.students.service import convert

    try:
        student = convert(db, enquiry.name, enquiry.phone, kind, student_id=student_id, create_new=create_new)
        now = utc_now()
        enquiry.status = "converted"
        enquiry.converted_student_id = student.id
        enquiry.converted_kind = kind
        enquiry.converted_at = now
        if kind == "trial":
            enquiry.trial_converted_at = now
        enquiry.follow_up_at = None
        enquiry.updated_at = now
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


def conversion_funnel(db: Session, since: datetime | None = None, until: datetime | None = None) -> dict:
    """Count real enquiry records by creation date; each enquiry is one unique lead.

    enquiry_to_enrolment: enquiries that now record an enrolment / all enquiries created in the period.
    trial_to_enrolment: enquiries that took a trial / of those, the ones that now record an enrolment.
    """
    scope = []
    if since is not None:
        scope.append(Enquiry.created_at >= since)
    if until is not None:
        scope.append(Enquiry.created_at < until)

    def count(*conditions) -> int:
        return db.scalar(select(func.count()).select_from(Enquiry).where(*scope, *conditions)) or 0

    total = count()
    enrolled = count(Enquiry.converted_kind == "enrolment")
    trials = count(Enquiry.trial_converted_at.is_not(None))
    trial_enrolled = count(Enquiry.trial_converted_at.is_not(None), Enquiry.converted_kind == "enrolment")
    return {
        "since": since,
        "until": until,
        "enquiry_to_enrolment": {"numerator": enrolled, "denominator": total,
                                 "rate": enrolled / total if total else None},
        "trial_to_enrolment": {"numerator": trial_enrolled, "denominator": trials,
                               "rate": trial_enrolled / trials if trials else None},
        "definitions": {
            "enquiry_to_enrolment": "Enquiries recording an enrolment divided by all enquiries created in the period.",
            "trial_to_enrolment": "Enquiries that took a trial and now record an enrolment, divided by enquiries that took a trial.",
        },
    }
