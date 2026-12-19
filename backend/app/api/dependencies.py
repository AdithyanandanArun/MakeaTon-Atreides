from typing import Annotated
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from app.db.session import get_db
from app.core.config import get_settings
from app.modules.identity.models import Account

DatabaseSession = Annotated[Session, Depends(get_db)]


def signing_key():
    key = get_settings().jwt_secret_key
    if len(key) < 32:
        raise HTTPException(
            503, "Configure JWT_SECRET_KEY with at least 32 random characters."
        )
    return key


def current_user(
    db: DatabaseSession,
    auth: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())],
):
    try:
        claims = jwt.decode(
            auth.credentials,
            signing_key(),
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]},
        )
        user = db.get(Account, int(claims["sub"]))
        if user and user.active:
            return user
    except (jwt.InvalidTokenError, ValueError):
        pass
    raise HTTPException(401, "Sign in again.")


CurrentUser = Annotated[Account, Depends(current_user)]


def staff(user, manager=False):
    if user.role != "manager" and (manager or user.role != "staff"):
        raise HTTPException(403, "Insufficient permissions.")
