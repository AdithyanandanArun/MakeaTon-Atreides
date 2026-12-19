"""Expose database and authorization dependencies to feature routers."""

from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyCookie
from sqlalchemy.orm import Session

from app.core.security import SESSION_COOKIE
from app.db.session import get_db
from app.modules.identity.models import Account, Role
from app.modules.identity.service import session_account

DatabaseSession = Annotated[Session, Depends(get_db)]
session_cookie = APIKeyCookie(name=SESSION_COOKIE, auto_error=False)
SessionToken = Annotated[str | None, Security(session_cookie)]


def current_user(db: DatabaseSession, token: SessionToken) -> Account:
    account = session_account(db, token)
    db.info["actor_id"] = account.id
    return account


CurrentUser = Annotated[Account, Depends(current_user)]


def require_roles(*roles: Role) -> Callable[..., Account]:
    def authorize(account: CurrentUser) -> Account:
        if account.role not in roles:
            raise HTTPException(403, "You do not have permission to perform this action.")
        return account

    return authorize
