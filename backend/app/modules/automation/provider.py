"""Opt-in outbound call gateway; no network access unless explicitly configured."""
import json
import os
import re
from dataclasses import dataclass
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class ProviderError(Exception):
    """A safe, operator-facing provider failure."""


class ProviderDisabled(ProviderError):
    """Calling is disabled or has incomplete configuration."""


@dataclass(frozen=True)
class CallRequest:
    key: str
    student_id: int
    booking_id: int
    start_at: str
    phone: str = ""
    pickup: str | None = None
    availability: tuple[tuple[str, str], ...] = ()
    call_id: int | None = None


class CallProvider(Protocol):
    def place(self, request: CallRequest) -> str:
        """Return a provider reference or raise ProviderError."""


class SandboxProvider:
    """Test adapter: its reference never represents a live call."""

    def place(self, request: CallRequest) -> str:
        return f"sandbox:{request.key}"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HTTPSProvider:
    """Gateway contract: POST JSON, return {"id": "..."}; redirects are forbidden."""

    def __init__(self, url: str, token: str):
        self.url, self.token = url, token

    def place(self, request: CallRequest) -> str:
        if not re.fullmatch(r"\+[1-9][0-9]{7,14}", request.phone):
            raise ProviderDisabled("A valid E.164 phone number is required for calling.")
        if not request.call_id:
            raise ProviderDisabled("Call identity is unavailable.")
        payload = {
            "call_id": request.call_id,
            "to": request.phone,
            "lesson_start_ist": request.start_at,
            "pickup": request.pickup,
            "available_slots_ist": [{"start": start, "end": end} for start, end in request.availability],
            "instructions": (
                "Identify yourself immediately as FirstGear's AI calling assistant. "
                "State the lesson date and time in India Standard Time and the pickup location from the supplied data; "
                "if pickup is missing say it is not specified. Ask whether the student wants to confirm, reschedule, "
                "or request a human callback. Offer only the supplied available slots; never invent availability. "
                "Do not claim a booking is confirmed or changed until FirstGear confirms the action. "
                "If no supplied slot works, request a human callback."
            ),
        }
        req = Request(self.url, data=json.dumps(payload).encode(), method="POST", headers={
            "Content-Type": "application/json", "Authorization": f"Bearer {self.token}",
            "Idempotency-Key": request.key,
        })
        try:
            with build_opener(_NoRedirect()).open(req, timeout=5) as response:
                raw = response.read(16385)
                if response.status not in (200, 201, 202) or len(raw) > 16384:
                    raise ProviderError("Call provider returned an invalid response.")
            result = json.loads(raw)
            ref = result.get("id") if isinstance(result, dict) else None
            if not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", ref):
                raise ProviderError("Call provider returned an invalid response.")
            return ref
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, UnicodeError):
            raise ProviderError("Call provider request failed.") from None


_provider: CallProvider | None = None


def get_provider() -> CallProvider:
    if _provider is not None:
        return _provider
    if os.environ.get("AUTOMATION_CALLS_ENABLED") != "true":
        raise ProviderDisabled("AI calling is disabled.")
    if os.environ.get("AUTOMATION_CALL_PROVIDER") == "bolna":
        from app.modules.automation.bolna import BolnaProvider

        return BolnaProvider.from_env()
    url = os.environ.get("AUTOMATION_CALL_PROVIDER_URL", "")
    token = os.environ.get("AUTOMATION_CALL_PROVIDER_TOKEN", "")
    try:
        parsed = urlsplit(url)
        valid = (parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password
                 and not parsed.fragment and not parsed.query and parsed.port in (None, 443))
    except ValueError:
        valid = False
    if not valid or not token or len(token) > 4096 or any(c in token for c in "\r\n"):
        raise ProviderDisabled("AI calling configuration is incomplete or invalid.")
    return HTTPSProvider(url, token)


def set_provider(provider: CallProvider | None) -> None:
    """Override the configured adapter; pass None to restore environment selection."""
    global _provider
    _provider = provider
