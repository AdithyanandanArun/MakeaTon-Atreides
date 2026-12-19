"""Provide credential hashing and HTTP session safeguards."""

from hashlib import sha256
from secrets import token_urlsafe

from fastapi import HTTPException, Request
from pwdlib import PasswordHash

from app.core.config import get_settings

SESSION_COOKIE = "firstgear_session"
password_hash = PasswordHash.recommended()


def new_session_token() -> str:
    return token_urlsafe(32)


def session_digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def validate_request_origin(request: Request) -> None:
    """Reject unsafe browser requests from origins outside the deployment."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return

    origin = request.headers.get("origin")
    if origin is None or origin == str(request.base_url).rstrip("/"):
        return
    if origin not in get_settings().cors_origins:
        raise HTTPException(403, "Request origin is not allowed.")
