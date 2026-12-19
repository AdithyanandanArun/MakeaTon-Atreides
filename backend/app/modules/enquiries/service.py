"""Coordinate lead persistence, reminders and reuse of student profiles."""

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import case, func, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.enquiries.models import Enquiry, EnquiryEvent, EnquiryExternalRef, digits_of, utc_now
from app.modules.enquiries.providers import ADAPTERS, RecordRejected
from app.modules.enquiries.schemas import ContactLog, EnquiryCreate, EnquiryUpdate
from app.modules.identity.models import OperationsAccount
from app.modules.students.phone import MIN_DIGITS, same_phone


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


# The channel a staff member was using when they logged a lead by hand, keyed by the lead's source.
SOURCE_CHANNEL = {"phone": "call", "whatsapp": "whatsapp", "walk_in": "walk_in"}
FUTURE_SLACK = timedelta(minutes=5)


def create_enquiry(db: Session, payload: EnquiryCreate, created_by_id: int) -> Enquiry:
    _check_assignee(db, payload.assigned_to_id)
    enquiry = Enquiry(**payload.model_dump(), created_by_id=created_by_id)
    db.add(enquiry)
    db.flush()
    db.add(EnquiryEvent(
        enquiry_id=enquiry.id, kind="created", channel=SOURCE_CHANNEL.get(payload.source),
        direction="inbound", actor_id=created_by_id, summary=payload.notes,
        details={"source": payload.source, "source_detail": payload.source_detail, "manual": True},
    ))
    db.commit()
    db.refresh(enquiry)
    return enquiry


def get_enquiry(db: Session, enquiry_id: int) -> Enquiry:
    enquiry = db.get(Enquiry, enquiry_id)
    if enquiry is None:
        raise EnquiryNotFound
    return enquiry


def search_predicate(term: str):
    """Match a name or email fragment, or a phone number however it was typed (spaces, dashes, +91)."""
    clauses = [Enquiry.name.icontains(term, autoescape=True), Enquiry.email.icontains(term, autoescape=True),
               Enquiry.phone.icontains(term, autoescape=True)]
    digits = digits_of(term)
    # A query of mostly digits and phone punctuation is a phone number; "Asha 2" is not.
    if len(digits) >= 3 and not any(character.isalpha() or character == "@" for character in term):
        clauses.append(Enquiry.phone_digits.contains(digits, autoescape=True))
        if len(digits) > 10:
            # Typed with a country code the stored number may lack, or vice versa.
            clauses.append(Enquiry.phone_digits.contains(digits[-10:], autoescape=True))
    return or_(*clauses)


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
    if search and search.strip():
        predicate = search_predicate(search.strip())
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


def update_enquiry(db: Session, enquiry_id: int, payload: EnquiryUpdate, actor_id: int | None = None) -> Enquiry:
    enquiry = get_enquiry(db, enquiry_id)
    if enquiry.status == "converted":
        raise EnquiryConflict("Converted enquiries are read-only.")
    changes = payload.model_dump(exclude_unset=True)
    if "assigned_to_id" in changes:
        _check_assignee(db, changes["assigned_to_id"])
    edited = {}
    for field, value in changes.items():
        before = getattr(enquiry, field)
        if field not in {"status", "closed_reason"} and before != value:
            edited[field] = [_brief(before), _brief(value)]
        setattr(enquiry, field, value)
    if edited:
        db.add(EnquiryEvent(enquiry_id=enquiry.id, kind="updated", actor_id=actor_id, details={"changes": edited}))
    if "status" in changes:
        # Lost leads keep their reason; reopening clears the closure record.
        enquiry.closed_at = utc_now() if changes["status"] == "closed" else None
        if changes["status"] == "open":
            enquiry.closed_reason = None
    enquiry.updated_at = utc_now()
    db.commit()
    db.refresh(enquiry)
    return enquiry


def _brief(value):
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str) and len(value) > 120:
        return value[:117] + "..."
    return value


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


# --- Intake: contact lookup, manual contact logging, history and provider imports -------------------------------

def find_matches(db: Session, *, phone: str | None = None, email: str | None = None, name: str | None = None,
                 status: str | None = None, exclude_id: int | None = None, limit: int = 10) -> list[Enquiry]:
    """Enquiries for the same person: same phone (country code ignored) or same email, newest first."""
    clauses = []
    digits = digits_of(phone)
    if digits:
        clauses.append(Enquiry.phone_digits.contains(digits[-MIN_DIGITS:], autoescape=True)
                       if len(digits) >= MIN_DIGITS else Enquiry.phone_digits == digits)
    if email and email.strip():
        clauses.append(func.lower(Enquiry.email) == email.strip().lower())
    if name and name.strip() and not clauses:
        clauses.append(Enquiry.name.icontains(name.strip(), autoescape=True))
    if not clauses:
        return []
    query = select(Enquiry).where(or_(*clauses))
    if status:
        query = query.where(Enquiry.status == status)
    if exclude_id is not None:
        query = query.where(Enquiry.id != exclude_id)
    rows = db.scalars(query.order_by(Enquiry.created_at.desc(), Enquiry.id.desc()).limit(200)).all()
    matched = [row for row in rows if (digits and same_phone(row.phone, phone))
               or (email and row.email and row.email.lower() == email.strip().lower())
               or (not digits and not email)]
    return matched[:limit]


def log_contact(db: Session, enquiry_id: int, payload: ContactLog, actor_id: int) -> EnquiryEvent:
    enquiry = db.get(Enquiry, enquiry_id, with_for_update=True)
    if enquiry is None:
        raise EnquiryNotFound
    now = utc_now()
    if payload.occurred_at is not None and payload.occurred_at > now + FUTURE_SLACK:
        raise HTTPException(422, "A contact cannot be logged in the future.")
    if payload.follow_up_at is not None:
        if enquiry.status != "open":
            raise EnquiryConflict("Only open enquiries can have a callback reminder.")
        enquiry.follow_up_at = payload.follow_up_at
        enquiry.updated_at = now
    event = EnquiryEvent(
        enquiry_id=enquiry.id, kind="contact", channel=payload.channel, direction=payload.direction,
        outcome=payload.outcome, summary=payload.summary, actor_id=actor_id,
        occurred_at=payload.occurred_at or now,
        details={"follow_up_at": payload.follow_up_at.isoformat()} if payload.follow_up_at else None,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def history(db: Session, enquiry_id: int, *, offset: int, limit: int) -> tuple[list[dict], int]:
    get_enquiry(db, enquiry_id)
    total = db.scalar(select(func.count()).select_from(EnquiryEvent).where(EnquiryEvent.enquiry_id == enquiry_id)) or 0
    rows = db.execute(
        select(EnquiryEvent, OperationsAccount.name)
        .outerjoin(OperationsAccount, OperationsAccount.id == EnquiryEvent.actor_id)
        .where(EnquiryEvent.enquiry_id == enquiry_id)
        .order_by(EnquiryEvent.occurred_at.desc(), EnquiryEvent.id.desc())
        .offset(offset).limit(limit)
    ).all()
    items = []
    for event, actor_name in rows:
        item = {column.name: getattr(event, column.name) for column in EnquiryEvent.__table__.columns}
        item["actor_name"] = actor_name
        items.append(item)
    return items, total


def _lock_contact(db: Session, phone_digits: str, email: str | None) -> None:
    """Serialize imports for one person so two concurrent batches cannot both create the lead."""
    if db.get_bind().dialect.name != "postgresql":
        return
    keys = [f"enquiry-phone:{phone_digits[-MIN_DIGITS:]}"]
    if email:
        keys.append(f"enquiry-email:{email.lower()}")
    for key in keys:
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": key})


def _existing_ref(db: Session, provider: str, external_id: str) -> EnquiryExternalRef | None:
    return db.scalar(select(EnquiryExternalRef).where(
        EnquiryExternalRef.provider == provider, EnquiryExternalRef.external_id == external_id))


def import_leads(db: Session, provider: str, records: list[dict], actor_id: int) -> dict:
    """Import provider records one transaction at a time.

    A record already imported (same provider id) is skipped. A new record for a person who already has an open
    enquiry is added to that enquiry's history instead of creating a second lead. Rejected rows never stop the
    rest, and re-running a whole batch is safe.
    """
    adapter = ADAPTERS[provider]
    rows = []
    for index, record in enumerate(records):
        try:
            lead = adapter.parse(record)
        except RecordRejected as error:
            rows.append({"index": index, "status": "rejected", "message": str(error), "warnings": []})
            continue
        row = _import_one(db, provider, lead, actor_id)
        rows.append({"index": index, "warnings": lead.warnings, **row})
    count = lambda status: sum(1 for row in rows if row["status"] == status)  # noqa: E731
    return {
        "provider": provider, "created": count("created"),
        "duplicates": count("duplicate_reference") + count("duplicate_contact"),
        "rejected": count("rejected"), "rows": rows,
    }


def _import_one(db: Session, provider: str, lead, actor_id: int) -> dict:
    try:
        _lock_contact(db, digits_of(lead.phone), lead.email)
        known = _existing_ref(db, provider, lead.external_id)
        if known is not None:
            db.rollback()
            return {"status": "duplicate_reference", "enquiry_id": known.enquiry_id,
                    "message": "Already imported from this provider."}
        channel = "whatsapp" if lead.source == "whatsapp" else None
        details = {"name": lead.name, "received_at": lead.received_at.isoformat() if lead.received_at else None}
        matches = find_matches(db, phone=lead.phone, email=lead.email, status="open", limit=1)
        if matches:
            enquiry = matches[0]
            db.add(EnquiryExternalRef(provider=provider, external_id=lead.external_id, enquiry_id=enquiry.id))
            db.add(EnquiryEvent(
                enquiry_id=enquiry.id, kind="import", channel=channel, direction="inbound", provider=provider,
                external_id=lead.external_id, actor_id=actor_id, summary=lead.notes,
                occurred_at=lead.received_at or utc_now(), details={**details, "linked_to_existing": True},
            ))
            db.commit()
            return {"status": "duplicate_contact", "enquiry_id": enquiry.id,
                    "message": f"Added to the open enquiry for this contact (#{enquiry.id})."}
        enquiry = Enquiry(
            name=lead.name, phone=lead.phone, email=lead.email, source=lead.source,
            source_detail=lead.source_detail, notes=lead.notes, created_by_id=actor_id,
        )
        db.add(enquiry)
        db.flush()
        db.add(EnquiryExternalRef(provider=provider, external_id=lead.external_id, enquiry_id=enquiry.id))
        db.add(EnquiryEvent(
            enquiry_id=enquiry.id, kind="created", channel=channel, direction="inbound", provider=provider,
            external_id=lead.external_id, actor_id=actor_id, summary=lead.notes,
            occurred_at=lead.received_at or utc_now(), details={**details, "imported": True},
        ))
        db.commit()
        return {"status": "created", "enquiry_id": enquiry.id, "message": None}
    except IntegrityError:
        # A concurrent import of the same provider id won the race.
        db.rollback()
        known = _existing_ref(db, provider, lead.external_id)
        if known is None:
            raise
        return {"status": "duplicate_reference", "enquiry_id": known.enquiry_id,
                "message": "Already imported from this provider."}
