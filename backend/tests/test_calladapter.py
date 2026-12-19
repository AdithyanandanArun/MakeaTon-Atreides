"""Outbound gateway contract, exercised without network access."""
import json
from datetime import timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo
from unittest.mock import patch
from urllib.error import URLError

import pytest
from sqlalchemy import select

from app.modules.automation import provider, service
from app.modules.automation.models import AutoCall
from app.modules.scheduling.models import Booking
from app.modules.students.models import Student
from test_automation import db, world, reserve  # noqa: F401


@pytest.fixture(autouse=True)
def clean_provider(monkeypatch):
    provider.set_provider(None)
    monkeypatch.delenv("AUTOMATION_CALLS_ENABLED", raising=False)
    monkeypatch.delenv("AUTOMATION_CALL_PROVIDER_URL", raising=False)
    monkeypatch.delenv("AUTOMATION_CALL_PROVIDER_TOKEN", raising=False)
    yield
    provider.set_provider(None)


def configure(monkeypatch):
    monkeypatch.setenv("AUTOMATION_CALLS_ENABLED", "true")
    monkeypatch.setenv("AUTOMATION_CALL_PROVIDER_URL", "https://gateway.example/calls")
    monkeypatch.setenv("AUTOMATION_CALL_PROVIDER_TOKEN", "secret-token")


class Response:
    status = 202
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self, limit): return b'{"id":"call-123"}'


def test_disabled_falls_back_without_network(db, world):
    reserve(db, world)
    with patch.object(provider, "build_opener", side_effect=AssertionError("network")):
        service.tick(db, world.now)
    call = db.scalar(select(AutoCall))
    assert call.status == "fallback" and "disabled" in call.last_error
    assert call.provider_ref is None and call.attempts == 0


def test_live_contract_uses_real_booking_and_stable_idempotency(db, world, monkeypatch):
    configure(monkeypatch)
    ab = reserve(db, world)
    booking = db.get(Booking, ab.booking_id)
    db.get(Student, world.student.id).phone = "+919876543210"
    db.flush()
    slot = SimpleNamespace(start_at=world.now + timedelta(days=3),
                           end_at=world.now + timedelta(days=3, hours=1), preference_mismatches=[])
    monkeypatch.setattr(service.scheduling, "list_availability", lambda *a, **kw: [slot])
    sent = []
    class Opener:
        def open(self, request, timeout):
            sent.append((request, timeout))
            return Response()
    monkeypatch.setattr(provider, "build_opener", lambda *a: Opener())
    service.tick(db, world.now)
    call = db.scalar(select(AutoCall))
    assert call.status == "placed" and call.provider_ref == "call-123"
    req, timeout = sent[0]
    data = json.loads(req.data)
    assert timeout == 5 and data["to"] == "+919876543210"
    assert data["pickup"] == booking.pickup
    assert data["lesson_start_ist"] == service._utc(booking.start_at).astimezone(ZoneInfo("Asia/Kolkata")).isoformat()
    assert data["available_slots_ist"] == [{"start": slot.start_at.astimezone(ZoneInfo("Asia/Kolkata")).isoformat(),
                                            "end": slot.end_at.astimezone(ZoneInfo("Asia/Kolkata")).isoformat()}]
    assert "AI calling assistant" in data["instructions"] and "only the supplied" in data["instructions"]
    assert req.get_header("Idempotency-key") == f"firstgear-auto-call-{call.id}"
    service.tick(db, world.now + timedelta(minutes=15))
    assert len(sent) == 1  # Acknowledged calls must not be dialled again.


def test_provider_error_is_redacted(monkeypatch):
    configure(monkeypatch)
    class Opener:
        def open(self, *args, **kwargs): raise URLError("secret-token +919876543210")
    monkeypatch.setattr(provider, "build_opener", lambda *a: Opener())
    with pytest.raises(provider.ProviderError, match="Call provider request failed") as exc:
        provider.get_provider().place(provider.CallRequest("x", 1, 1, "2026-01-01", phone="+919876543210", call_id=1))
    assert "secret" not in str(exc.value) and "+91" not in str(exc.value)


@pytest.mark.parametrize("url", ["http://example.com", "https://user:pass@example.com", "https://example.com/?token=secret", "https://example.com:444/"])
def test_invalid_config_disabled(monkeypatch, url):
    configure(monkeypatch)
    monkeypatch.setenv("AUTOMATION_CALL_PROVIDER_URL", url)
    with pytest.raises(provider.ProviderDisabled):
        provider.get_provider()
