"""Shared authentication budgets and privacy-safe HTTP telemetry."""

import json
import logging
from hashlib import sha256
from ipaddress import IPv6Address, ip_address, ip_network
from time import perf_counter, time
from uuid import uuid4

from fastapi import HTTPException, Request
from sqlalchemy import BigInteger, String, case, delete, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Mapped, mapped_column
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.api.dependencies import DatabaseSession
from app.db.base import Base

logger = logging.getLogger("firstgear.http")
logger.setLevel(logging.INFO)
if not logger.hasHandlers():
    logger.addHandler(logging.StreamHandler())

# Budgets per minute. All invitation tokens share the same budget for a given IP.
AUTH_BUDGETS = {
    "login": 30,
    "signup": 12,
    "register_first_owner": 8,
    "forgot_password": 8,
    "reset_password": 12,
    "preview_invitation": 30,
    "activate_invitation": 12,
    "change_password": 12,
}


class AuthBudget(Base):
    __tablename__ = "auth_budgets"

    bucket: Mapped[str] = mapped_column(String(64), primary_key=True)
    window: Mapped[int] = mapped_column(BigInteger, index=True)
    requests: Mapped[int]


def _client_network(request: Request) -> str:
    # Uvicorn resolves forwarded headers only for configured trusted proxy peers.
    host = request.client.host if request.client else "unknown"
    try:
        address = ip_address(host)
    except ValueError:
        return "unknown"
    if isinstance(address, IPv6Address):
        return str(address.ipv4_mapped or ip_network((address, 64), strict=False))
    return str(address)


def throttle_auth(request: Request, db: DatabaseSession) -> None:
    """Atomically reserve a request before password hashing, including failed requests."""
    route = request.scope["route"]
    limit = AUTH_BUDGETS.get(route.name)
    if not limit or "identity" not in route.tags:
        return
    window, elapsed = divmod(int(time()), 60)
    key = sha256(f"{route.name}:{_client_network(request)}".encode()).hexdigest()
    engine = db.get_bind().engine
    insert = sqlite_insert if engine.dialect.name == "sqlite" else postgres_insert
    statement = insert(AuthBudget).values(bucket=key, window=window, requests=1)

    existing = AuthBudget.window == window
    statement = statement.on_conflict_do_update(
        index_elements=[AuthBudget.bucket],
        set_={"window": window, "requests": case((existing, AuthBudget.requests + 1), else_=1)},
        where=(AuthBudget.window < window) | (existing & (AuthBudget.requests < limit)),
    ).returning(AuthBudget.requests)
    try:
        # A failed login rolls back the request transaction. Keep the counter independent.
        with engine.begin() as connection:
            used = connection.scalar(statement)
            if used == 1:
                expired = (select(AuthBudget.bucket).where(AuthBudget.window < window - 2)
                           .limit(100).with_for_update(skip_locked=True))
                connection.execute(delete(AuthBudget).where(
                    AuthBudget.bucket.in_(expired), AuthBudget.window < window - 2,
                ))
    except SQLAlchemyError as exc:
        raise HTTPException(503, "Authentication is temporarily unavailable.") from exc
    if used is None:
        raise HTTPException(429, "Too many attempts. Please try again shortly.",
                            headers={"Retry-After": str(60 - elapsed)})


class RequestPolicy:
    """Use route templates only. Even unmatched paths may contain invitation secrets."""

    def __init__(self, app: ASGIApp, api_prefix: str):
        self.app = app
        self.api_prefix = api_prefix.rstrip("/") + "/"

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = perf_counter()
        request_id = uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        status = 500

        async def send_response(message: Message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "no-referrer"
                if scope["path"].startswith(self.api_prefix):
                    headers["Cache-Control"] = "private, no-store"
            await send(message)

        try:
            await self.app(scope, receive, send_response)
        finally:
            duration = round((perf_counter() - started) * 1000, 1)
            slow = duration >= 1500
            level = logging.ERROR if status >= 500 else logging.WARNING if slow or status == 409 else logging.INFO
            logger.log(level, json.dumps({
                "event": "http_request", "request_id": request_id,
                "method": scope["method"], "route": getattr(scope.get("route"), "path", "unmatched"),
                "status": status, "duration_ms": duration, "slow": slow,
            }, separators=(",", ":")))
