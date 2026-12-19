"""Expose database and authorization dependencies to feature routers."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyCookie
from sqlalchemy.orm import Session

from app.core.security import SESSION_COOKIE
from app.db.session import get_db
from app.modules.identity.models import (
    Account,
    OperationsAccount,
    Role,
    operations_role,
)
from app.modules.identity.service import session_account

DatabaseSession = Annotated[Session, Depends(get_db)]
session_cookie = APIKeyCookie(name=SESSION_COOKIE, auto_error=False)
SessionToken = Annotated[str | None, Security(session_cookie)]


def pending_password_user(db: DatabaseSession, token: SessionToken) -> Account:
    """Resolve the session without the temporary-password gate; only /me and the password change use it."""
    account = session_account(db, token)
    db.info["actor_id"] = account.id
    return account


PasswordChangeUser = Annotated[Account, Depends(pending_password_user)]


def current_user(account: PasswordChangeUser) -> Account:
    if account.must_change_password:
        raise HTTPException(403, "Change your temporary password to continue.",
                            headers={"X-Password-Change-Required": "true"})
    return account


CurrentUser = Annotated[Account, Depends(current_user)]


def require_roles(*roles: Role) -> Callable[..., Account]:
    def authorize(account: CurrentUser) -> Account:
        if account.role not in roles:
            raise HTTPException(403, "You do not have permission to perform this action.")
        return account

    return authorize


def operations_user(db: DatabaseSession, account: CurrentUser) -> OperationsAccount:
    # Parent access is restricted to the linked-child APIs, never the shared
    # operations projection (several older views assume all other roles are staff).
    if account.role == Role.PARENT:
        raise HTTPException(403, "Use your linked learner dashboard.")
    profile = db.get(OperationsAccount, account.operations_id)
    if not profile or not profile.active or profile.role != operations_role(account.role):
        raise HTTPException(403, "Your operations profile is unavailable.")
    return profile


OperationsUser = Annotated[OperationsAccount, Depends(operations_user)]


def staff(user: OperationsAccount, manager: bool = False) -> None:
    if user.role != "manager" and (manager or user.role != "staff"):
        raise HTTPException(403, "Insufficient permissions.")
