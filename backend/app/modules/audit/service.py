"""Provide transaction-scoped audit recording and assigned-instructor checks."""

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import column, select, table
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.integrations.operations import is_available, require_available
from app.modules.audit.models import AuditEvent, InstructorAccountLink
from app.modules.identity.models import Account, Role

allocations = table("allocations", column("student_id"), column("instructor_id"))
instructors = table("instructors", column("id"), column("active"))


def record_change(db: Session, actor_id: UUID | None, action: str, target_type: str,
                  target_id: int | UUID | str) -> None:
    """Add an event to the mutation's transaction and let the caller commit it."""
    db.add(AuditEvent(actor_id=actor_id, action=action, target_type=target_type, target_id=str(target_id)))


def is_assigned(db: Session, actor: Account, student_id: int) -> bool:
    if actor.role != Role.INSTRUCTOR or not is_available(db, allocations.name):
        return False
    return db.scalar(select(allocations.c.student_id).join(
        InstructorAccountLink, allocations.c.instructor_id == InstructorAccountLink.instructor_id,
    ).where(allocations.c.student_id == student_id,
            InstructorAccountLink.account_id == actor.id)) is not None


def link_instructor(db: Session, actor: Account, account_id: UUID, instructor_id: int) -> None:
    account = db.get(Account, account_id)
    if account is None or account.role != Role.INSTRUCTOR or not account.active:
        raise HTTPException(409, "Select an active instructor account.")
    if account.operations_id != instructor_id:
        raise HTTPException(409, "Use the operations ID assigned to this instructor account.")
    require_available(db, instructors.name)
    if db.scalar(select(instructors.c.id).where(
        instructors.c.id == instructor_id, instructors.c.active.is_(True),
    )) is None:
        raise HTTPException(404, "Active operations instructor not found.")
    statement = insert(InstructorAccountLink).values(account_id=account_id, instructor_id=instructor_id)
    try:
        db.execute(statement.on_conflict_do_update(
            index_elements=[InstructorAccountLink.account_id],
            set_={"instructor_id": statement.excluded.instructor_id},
        ))
        record_change(db, actor.id, "instructor.linked", "account", account_id)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(exc.orig, "sqlstate", None) != "23505":
            raise
        raise HTTPException(409, "That operations instructor is already linked to another account.") from exc


def audit_operations_flush(db: Session, _flush_context) -> None:
    """Audit bookings and payment rows flushed through the shared database session."""
    targets = {"bookings": "booking", "billing_payments": "payment"}
    events = []
    for entries, verb in ((db.new, "created"), (db.dirty, "updated"), (db.deleted, "deleted")):
        for row in entries:
            target = targets.get(getattr(row, "__tablename__", None))
            if target is None or (verb == "updated" and not db.is_modified(row, include_collections=False)):
                continue
            events.append({
                "actor_id": db.info.get("actor_id"),
                "action": f"{target}.{verb}",
                "target_type": target,
                "target_id": str(row.id),
            })
    if events:
        db.connection().execute(AuditEvent.__table__.insert(), events)
