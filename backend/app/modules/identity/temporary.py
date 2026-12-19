"""Let a manager give a walk-in learner a one-time temporary password for an existing profile.

The password is generated here, returned once and stored only as a hash. It is never
logged or audited. The account is unusable until its owner replaces the password.
"""

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import DatabaseSession, require_roles
from app.core.security import new_session_token, password_hash
from app.modules.audit.service import record_change
from app.modules.identity.models import Account, AccountInvitation, OperationsAccount, Role
from app.modules.identity.schemas import TemporaryPasswordInput, TemporaryPasswordIssued
from app.modules.students.models import Student

TEMPORARY_LIFETIME = timedelta(hours=24)

router = APIRouter(prefix="/auth", tags=["identity"])
Manager = Annotated[Account, Depends(require_roles(Role.MANAGER, Role.ADMINISTRATOR))]


def issue(db: Session, actor: Account, student_id: int, email: str | None) -> TemporaryPasswordIssued:
    student = db.get(Student, student_id, with_for_update=True)
    if student is None:
        raise HTTPException(404, "Student profile not found.")
    if student.account_id is not None:
        raise HTTPException(409, "This learner already has a login.")
    profile = db.get(OperationsAccount, student.id, with_for_update=True)
    address = email.casefold() if email else profile.email
    if profile.email and address != profile.email:
        raise HTTPException(409, "This profile already uses a different email address.")
    if not address:
        raise HTTPException(422, "Provide an email address for this learner.")
    password = new_session_token()
    expires_at = datetime.now(UTC) + TEMPORARY_LIFETIME
    account = Account(
        operations_id=profile.id, email=address, display_name=profile.name, role=Role.STUDENT,
        password_hash=password_hash.hash(password),
        must_change_password=True, temporary_expires_at=expires_at,
    )
    try:
        db.add(account)
        profile.email = address
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if getattr(exc.orig, "sqlstate", None) not in (None, "23505"):
            raise
        raise HTTPException(409, "An account already uses that email address.") from exc
    student.account_id = account.id
    # The account now exists, so any open activation link could only fail; retire it.
    db.execute(update(AccountInvitation).where(
        AccountInvitation.operations_id == profile.id,
        AccountInvitation.consumed_at.is_(None), AccountInvitation.revoked_at.is_(None),
    ).values(revoked_at=datetime.now(UTC)))
    record_change(db, actor.id, "account.temporary_password_issued", "account", account.id)
    db.commit()
    return TemporaryPasswordIssued(
        account_id=account.id, email=address, password=password, expires_at=expires_at,
    )


@router.post("/students/{student_id}/temporary-password", status_code=201,
             response_model=TemporaryPasswordIssued)
def issue_temporary_password(student_id: int, data: TemporaryPasswordInput,
                             db: DatabaseSession, actor: Manager):
    return issue(db, actor, student_id, data.email)
