"""Bolna's outbound calls and authenticated post-call results."""
import json
import os
import re
from typing import Literal
from urllib.error import URLError
from urllib.request import Request, build_opener
from uuid import UUID

from app.modules.automation.provider import (
    CallRequest,
    ProviderDisabled,
    ProviderError,
    _NoRedirect,
)

HOST = "https://api.bolna.ai"
REFERENCE_PREFIX = "bolna:"
DISPATCHING = f"{REFERENCE_PREFIX}dispatching"
TERMINAL_FAILURES = {"no-answer", "busy", "failed", "canceled", "stopped", "error", "balance-low"}
PHONE = re.compile(r"\+[1-9][0-9]{7,14}")


class BolnaProvider:
    def __init__(self, key: str, agent_id: str, caller: str, test_recipient: str):
        self.key = key
        self.agent_id = agent_id
        self.caller = caller
        self.test_recipient = test_recipient

    @classmethod
    def from_env(cls):
        key = os.environ.get("BOLNA_API_KEY", "").strip()
        caller = os.environ.get("BOLNA_FROM_PHONE_NUMBER", "").strip()
        test_recipient = os.environ.get("BOLNA_TEST_RECIPIENT", "").strip()
        try:
            agent_id = str(UUID(os.environ.get("BOLNA_AGENT_ID", "")))
        except ValueError:
            raise ProviderDisabled("Bolna configuration is incomplete or invalid.") from None
        if (not key or not key.isascii() or any(c.isspace() for c in key)
                or not PHONE.fullmatch(caller) or (test_recipient and not PHONE.fullmatch(test_recipient))):
            raise ProviderDisabled("Bolna configuration is incomplete or invalid.")
        return cls(key, agent_id, caller, test_recipient)

    def validate_recipient(self, phone: str) -> None:
        if not PHONE.fullmatch(phone):
            raise ProviderDisabled("A valid E.164 phone number is required for calling.")
        if self.test_recipient and phone != self.test_recipient:
            raise ProviderDisabled("Bolna is configured for a single test recipient.")

    @staticmethod
    def recipient_number(phone: str | None) -> str:
        number = (phone or "").strip()
        return "+91" + number if re.fullmatch(r"[6-9][0-9]{9}", number) else number

    def _request(self, path: str, payload: dict | None = None) -> dict:
        request = Request(HOST + path, data=json.dumps(payload).encode() if payload is not None else None, headers={
            "Authorization": f"Bearer {self.key}", "Content-Type": "application/json",
        })
        limit = 2 * 1024 * 1024
        try:
            with build_opener(_NoRedirect()).open(request, timeout=5) as response:
                body = response.read(limit + 1)
            result = json.loads(body) if len(body) <= limit else None
        except (URLError, OSError, ValueError):
            raise ProviderError("Bolna request failed.") from None
        if not isinstance(result, dict):
            raise ProviderError("Bolna returned an invalid response.")
        return result

    def place(self, request: CallRequest) -> str:
        self.validate_recipient(request.phone)
        result = self._request("/call", {
            "agent_id": self.agent_id,
            "recipient_phone_number": request.phone,
            "from_phone_number": self.caller,
            "user_data": {
                "lesson_start_ist": request.start_at,
                "pickup": request.pickup or "not specified",
            },
        })
        try:
            execution_id = UUID(str(result.get("execution_id")))
        except ValueError:
            raise ProviderError("Bolna did not return an execution ID.") from None
        return f"{REFERENCE_PREFIX}{execution_id}"

    def outcome(self, reference: str) -> Literal["confirm", "human"] | None:
        try:
            execution_id = str(UUID(reference.removeprefix(REFERENCE_PREFIX)))
        except ValueError:
            raise ProviderError("Invalid Bolna execution reference.") from None
        execution = self._request(f"/executions/{execution_id}")
        if execution.get("id") != execution_id or execution.get("agent_id") != self.agent_id:
            raise ProviderError("Bolna returned an unexpected execution.")
        status = execution.get("status")
        if not isinstance(status, str):
            raise ProviderError("Bolna returned an invalid execution status.")
        if status in TERMINAL_FAILURES:
            return "human"
        if status != "completed":
            return None
        extracted = execution.get("extracted_data")
        category = extracted.get("FirstGear Booking") if isinstance(extracted, dict) else None
        disposition = category.get("Lesson outcome") if isinstance(category, dict) else None
        if not isinstance(disposition, dict):
            return "human"
        confidence = disposition.get("confidence")
        if (execution.get("answered_by_voice_mail") is not True
                and disposition.get("objective") == "confirm"
                and type(confidence) in (float, int) and 0.9 <= confidence <= 1):
            return "confirm"
        return "human"
