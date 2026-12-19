"""Centralize JWT verification and role/resource authorization helpers.

Shared contract with identity/authentication (Issue #2):
Bearer JWT tokens carry:
- ``sub``: unique user identifier (string)
- ``role``: one of ``student``, ``instructor``, ``manager``, ``technical_staff``, ``admin``
- ``student_id`` (optional): defaults to ``sub`` when role is ``student``
- ``full_name`` / ``email`` (optional): display metadata

Protected endpoints never fall back to a dummy user; missing or invalid tokens
always receive HTTP 401 with ``WWW-Authenticate: Bearer``.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Annotated, Callable

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import get_settings


class UserRole(StrEnum):
    """Canonical FirstGear role vocabulary shared across feature branches."""

    STUDENT = "student"
    INSTRUCTOR = "instructor"
    MANAGER = "manager"
    TECHNICAL_STAFF = "technical_staff"
    ADMIN = "admin"


STAFF_ROLES: frozenset[UserRole] = frozenset({
    UserRole.INSTRUCTOR,
    UserRole.MANAGER,
    UserRole.TECHNICAL_STAFF,
    UserRole.ADMIN,
})

LEARNING_AUTHOR_ROLES: frozenset[UserRole] = frozenset({
    UserRole.INSTRUCTOR,
    UserRole.MANAGER,
    UserRole.TECHNICAL_STAFF,
    UserRole.ADMIN,
})


@dataclass(frozen=True, slots=True)
class AuthenticatedUser:
    """Verified actor extracted from a signed bearer token."""

    user_id: str
    role: UserRole
    student_id: str | None = None
    full_name: str | None = None
    email: str | None = None

    @property
    def effective_student_id(self) -> str | None:
        if self.student_id:
            return self.student_id
        if self.role == UserRole.STUDENT:
            return self.user_id
        return None


_bearer_scheme = HTTPBearer(auto_error=False)


def _get_signing_key() -> str:
    settings = get_settings()
    if settings.jwt_secret_key:
        return settings.jwt_secret_key
    if settings.app_env.lower() in {"development", "test", "local"}:
        return "firstgear-dev-only-jwt-secret-change-in-production"
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Authentication signing key is not configured.",
    )


def create_access_token(
    *,
    user_id: str,
    role: UserRole | str,
    student_id: str | None = None,
    full_name: str | None = None,
    email: str | None = None,
    expires_minutes: int | None = None,
) -> str:
    """Issue a signed JWT following the shared FirstGear claims contract."""
    settings = get_settings()
    role_enum = UserRole(role)
    ttl = expires_minutes if expires_minutes is not None else settings.access_token_expire_minutes
    now = datetime.now(UTC)
    payload: dict[str, object] = {
        "sub": user_id,
        "role": role_enum.value,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl)).timestamp()),
    }
    if student_id:
        payload["student_id"] = student_id
    if full_name:
        payload["full_name"] = full_name
    if email:
        payload["email"] = email
    return jwt.encode(payload, _get_signing_key(), algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> AuthenticatedUser:
    """Validate signature, expiry and role claim of a bearer JWT."""
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            _get_signing_key(),
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "role", "exp"]},
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    sub = str(payload.get("sub", "")).strip()
    raw_role = str(payload.get("role", "")).strip()
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token is missing subject.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        role = UserRole(raw_role)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has an unknown role.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    student_id = payload.get("student_id")
    return AuthenticatedUser(
        user_id=sub,
        role=role,
        student_id=str(student_id) if student_id is not None else None,
        full_name=str(payload["full_name"]) if payload.get("full_name") is not None else None,
        email=str(payload["email"]) if payload.get("email") is not None else None,
    )


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
) -> AuthenticatedUser:
    """Resolve the current authenticated actor or fail with 401."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(credentials.credentials)


def require_roles(*allowed_roles: UserRole) -> Callable[[AuthenticatedUser], AuthenticatedUser]:
    """Dependency factory enforcing that the current user holds an allowed role."""
    allowed = frozenset(allowed_roles)

    def _checker(user: Annotated[AuthenticatedUser, Depends(get_current_user)]) -> AuthenticatedUser:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action.",
            )
        return user

    return _checker


def assert_student_self_or_staff(user: AuthenticatedUser, target_student_id: str) -> None:
    """Ensure students can only access their own records while staff can view authorized students."""
    if user.role in STAFF_ROLES:
        return
    if user.role == UserRole.STUDENT and user.effective_student_id == target_student_id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Students may only access their own records.",
    )
