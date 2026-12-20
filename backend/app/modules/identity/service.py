"""Handle account creation, credential verification and session revocation."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import delete, or_, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import new_session_token, password_hash, session_digest
from app.modules.audit.service import record_change
from app.modules.identity.models import (
    Account,
    LoginSession,
    OperationsAccount,
    PasswordReset,
    Role,
    operations_role,
)
from app.modules.identity.schemas import AccountUpdate, Signup
from app.modules.students.models import Student

DUMMY_PASSWORD_HASH = password_hash.hash(new_session_token())


def owner_exists(db: Session) -> bool:
    return db.scalar(select(Account.id).where(Account.role == Role.ADMINISTRATOR).limit(1)) is not None


def lock_initial_owner_setup(db: Session) -> None:
    """Serialize first-Owner creation across web requests and startup bootstrap."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(1347953851, 1)"))


def create_account(
    db: Session,
    data: Signup,
    role: Role,
    actor_id: UUID | None = None,
    *,
    commit: bool = True,
    temporary_expires_at: datetime | None = None,
) -> Account:
    account = Account(
        email=data.email.casefold(),
        display_name=data.display_name,
        password_hash=password_hash.hash(data.password.get_secret_value()),
        role=role,
        must_change_password=temporary_expires_at is not None,
        temporary_expires_at=temporary_expires_at,
    )
    student_id = getattr(data, "student_id", None)
    try:
        if student_id is not None:
            student = db.get(Student, student_id, with_for_update=True)
            if role != Role.STUDENT or not student or student.account_id is not None:
                raise HTTPException(409, "Select an unlinked converted student.")
            profile = db.get(OperationsAccount, student.id)
        else:
            profile = OperationsAccount(role=operations_role(role))
            db.add(profile)
        profile.name = account.display_name
        profile.email = account.email
        db.flush()
        account.operations_id = profile.id
        db.add(account)
        db.flush()
        if student_id is not None:
            student.account_id = account.id
        record_change(db, actor_id, "account.created", "account", account.id)
        if commit:
            db.commit()
    except IntegrityError as exc:
        db.rollback()
        if (getattr(exc.orig, "sqlstate", None) != "23505"
                and getattr(exc.orig, "sqlite_errorname", None) != "SQLITE_CONSTRAINT_UNIQUE"):
            raise
        raise HTTPException(409, "An account already uses that email address.") from exc
    return account


def authenticate(db: Session, email: str, password: str) -> Account:
    account = db.scalar(select(Account).where(Account.email == email.casefold()).with_for_update())
    stored_hash = account.password_hash if account else DUMMY_PASSWORD_HASH
    verified, upgraded_hash = password_hash.verify_and_update(password, stored_hash)
    if not account or not verified or not account.active or temporary_expired(account):
        raise unauthenticated("Invalid email or password.")
    if upgraded_hash:
        account.password_hash = upgraded_hash
    return account


def unauthenticated(message: str = "Sign in to continue.") -> HTTPException:
    return HTTPException(401, message, headers={"WWW-Authenticate": "Session"})


def temporary_expired(account: Account) -> bool:
    return bool(account.must_change_password and account.temporary_expires_at
                and as_utc(account.temporary_expires_at) <= datetime.now(UTC))


def as_utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)  # SQLite drops tzinfo


def start_session(db: Session, account: Account) -> tuple[str, int]:
    token = new_session_token()
    lifetime = timedelta(minutes=get_settings().session_expire_minutes)
    if account.must_change_password and account.temporary_expires_at:
        # A temporary session can never outlive the temporary password.
        lifetime = min(lifetime, as_utc(account.temporary_expires_at) - datetime.now(UTC))
    db.add(LoginSession(
        token_digest=session_digest(token),
        account_id=account.id,
        expires_at=datetime.now(UTC) + lifetime,
    ))
    db.commit()
    return token, int(lifetime.total_seconds())


def revoke_session(db: Session, token: str | None, *, commit: bool = True) -> None:
    if token:
        db.execute(delete(LoginSession).where(LoginSession.token_digest == session_digest(token)))
        if commit:
            db.commit()


def session_account(db: Session, token: str | None) -> Account:
    if not token or len(token) != 43:
        raise unauthenticated()
    account = db.scalar(
        select(Account)
        .join(LoginSession, LoginSession.account_id == Account.id)
        .where(
            LoginSession.token_digest == session_digest(token),
            LoginSession.expires_at > datetime.now(UTC),
            Account.active.is_(True),
        )
    )
    if account is None or temporary_expired(account):
        raise unauthenticated()
    return account


def change_password(db: Session, account: Account, current_password: str, new_password: str) -> None:
    locked = db.get(Account, account.id, with_for_update=True, populate_existing=True)
    if locked is None or not locked.active:
        raise unauthenticated()
    if not password_hash.verify(current_password, locked.password_hash):
        raise HTTPException(400, "The current password is incorrect.")
    if new_password == current_password:
        raise HTTPException(400, "Choose a password different from the current one.")
    locked.password_hash = password_hash.hash(new_password)
    locked.must_change_password = False
    locked.temporary_expires_at = None
    revoke_account_sessions(db, locked.id)
    db.commit()


def update_account(db: Session, account_id: UUID, actor: Account, data: AccountUpdate) -> Account:
    if account_id == actor.id and (not data.active or data.role != Role.ADMINISTRATOR):
        raise HTTPException(409, "You cannot remove your own administrator access.")
    account = db.get(Account, account_id, with_for_update=True, populate_existing=True)
    if account is None:
        raise HTTPException(404, "Account not found.")
    if account.role != data.role or account.active != data.active:
        account.role = data.role
        account.active = data.active
        profile = db.get(OperationsAccount, account.operations_id)
        profile.role = operations_role(account.role)
        profile.active = account.active
        revoke_account_sessions(db, account.id)
        record_change(db, actor.id, "account.permissions_changed", "account", account.id)
    db.commit()
    return account


def revoke_account_sessions(db: Session, account_id: UUID) -> None:
    db.execute(delete(LoginSession).where(LoginSession.account_id == account_id))
    db.execute(delete(PasswordReset).where(PasswordReset.account_id == account_id))


LEARNER_OR_GUARDIAN_ROLES = (Role.STUDENT, Role.PARENT)


def set_learner_or_guardian_access(db: Session, actor: Account, account_id: UUID, active: bool) -> Account:
    """Suspend or restore a learner or guardian login while keeping every record they own."""
    account = db.get(Account, account_id, with_for_update=True, populate_existing=True)
    if account is None or account.role not in LEARNER_OR_GUARDIAN_ROLES:
        raise HTTPException(404, "Account not found.")
    if account.id == actor.id:
        raise HTTPException(409, "You cannot change your own access here.")
    if account.active != active:
        account.active = active
        profile = db.get(OperationsAccount, account.operations_id)
        profile.active = active
        if not active:
            revoke_account_sessions(db, account.id)
        record_change(db, actor.id, "account.access_changed", "account", account.id)
    db.commit()
    return account


def directory_scope(query, q: str | None, role: Role | None, active: bool | None):
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        query = query.where(or_(Account.display_name.ilike(pattern), Account.email.ilike(pattern)))
    if role is not None:
        query = query.where(Account.role == role)
    if active is not None:
        query = query.where(Account.active.is_(active))
    return query
