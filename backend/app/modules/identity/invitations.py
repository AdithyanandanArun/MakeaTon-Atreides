"""Issue single-use activation links so walk-in learners and guardians set their own credentials.

Staff never see or choose a learner's or guardian's password. The raw token is
returned once to the issuing staff member; only its SHA-256 digest is stored.
Services flush and let the endpoint own the commit.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import new_session_token, password_hash, session_digest
from app.modules.audit.service import record_change
from app.modules.identity.models import (
    Account,
    AccountInvitation,
    OperationsAccount,
    Role,
)
from app.modules.students.models import Student

INVITATION_LIFETIME = timedelta(days=7)
INVALID_INVITATION = "This activation link is invalid or has expired."
PURPOSE_ROLE = {"student": Role.STUDENT, "parent": Role.PARENT}


def _now() -> datetime:
    return datetime.now(UTC)


def _open_filter():
    return (AccountInvitation.consumed_at.is_(None), AccountInvitation.revoked_at.is_(None),
            AccountInvitation.expires_at > _now())


def issue(db: Session, profile: OperationsAccount, purpose: str, actor_id: UUID,
          email: str | None = None) -> tuple[AccountInvitation, str]:
    """Replace any open invitation for the profile and return the new single-use token.

    The link is bound to one email address: the profile's own address when it has
    one, otherwise the address staff supplied.
    """
    address = email.casefold() if email else None
    if profile.email is not None and address is not None and address != profile.email:
        raise HTTPException(409, "This profile already uses a different email address.")
    db.execute(update(AccountInvitation).where(
        AccountInvitation.operations_id == profile.id,
        AccountInvitation.consumed_at.is_(None), AccountInvitation.revoked_at.is_(None),
    ).values(revoked_at=_now()))
    token = new_session_token()
    invitation = AccountInvitation(
        token_digest=session_digest(token), purpose=purpose, operations_id=profile.id,
        email=profile.email or address, expires_at=_now() + INVITATION_LIFETIME,
        created_by_account_id=actor_id,
    )
    db.add(invitation)
    db.flush()
    record_change(db, actor_id, "account.invitation_issued", "operations_account", profile.id)
    return invitation, token


def _find(db: Session, token: str, *, lock: bool = False) -> AccountInvitation:
    if not token or len(token) != 43:
        raise HTTPException(404, INVALID_INVITATION)
    query = select(AccountInvitation).where(
        AccountInvitation.token_digest == session_digest(token), *_open_filter(),
    )
    invitation = db.scalar(query.with_for_update() if lock else query)
    if invitation is None:
        raise HTTPException(404, INVALID_INVITATION)
    return invitation


def preview(db: Session, token: str) -> tuple[AccountInvitation, OperationsAccount]:
    invitation = _find(db, token)
    return invitation, db.get(OperationsAccount, invitation.operations_id)


def activate(db: Session, token: str, email: str, password: str) -> Account:
    """Create the credential for a learner or guardian profile exactly once."""
    invitation = _find(db, token, lock=True)
    profile = db.get(OperationsAccount, invitation.operations_id, with_for_update=True)
    address = email.casefold()
    if invitation.email is not None and invitation.email != address:
        raise HTTPException(409, "Use the email address this activation link was issued for.")
    student = None
    if invitation.purpose == "student":
        student = db.get(Student, profile.id, with_for_update=True)
        if student is None or student.account_id is not None:
            raise HTTPException(409, "This learner profile already has an account.")
    account = Account(
        operations_id=profile.id, email=address, display_name=profile.name,
        password_hash=password_hash.hash(password), role=PURPOSE_ROLE[invitation.purpose],
    )
    try:
        db.add(account)
        profile.email = address
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        if getattr(exc.orig, "sqlstate", None) != "23505":
            raise
        raise HTTPException(409, "An account already uses that email address.") from exc
    if student is not None:
        student.account_id = account.id
    invitation.consumed_at = _now()
    record_change(db, account.id, "account.activated", "account", account.id)
    db.commit()
    return account
