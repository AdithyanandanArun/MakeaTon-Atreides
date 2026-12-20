"""Bolna booking calls with real FirstGear scheduling and simulated provider responses."""
import json
from datetime import timedelta
from unittest.mock import Mock
from urllib.error import URLError

import pytest
from app.modules.automation import bolna, provider, service
from app.modules.automation.models import AutoCall
from app.modules.notifications.models import Call
from app.modules.students.models import Student
from sqlalchemy import select
from test_automation import reserve

pytest_plugins = ("test_automation",)

AGENT = "d6dc6294-599a-4f5e-ad75-4db882043966"
EXECUTION = "59686e92-7e55-4497-a8a2-18da117d96d5"
RECIPIENT = "+919876543210"


@pytest.fixture
def api(db, world, monkeypatch):
    monkeypatch.setattr(provider, "_provider", None)
    for key, value in {
        "AUTOMATION_CALLS_ENABLED": "true", "AUTOMATION_CALL_PROVIDER": "bolna",
        "BOLNA_API_KEY": "fake-key", "BOLNA_AGENT_ID": AGENT,
        "BOLNA_FROM_PHONE_NUMBER": "+919123450000", "BOLNA_TEST_RECIPIENT": RECIPIENT,
    }.items():
        monkeypatch.setenv(key, value)
    db.get(Student, world.student.id).phone = RECIPIENT[3:]
    db.commit()
    mock = Mock()
    monkeypatch.setattr(bolna, "build_opener", lambda *args: mock)
    return mock


def response(body):
    result = Mock()
    result.read.return_value = json.dumps(body).encode()
    context = Mock()
    context.__enter__ = Mock(return_value=result)
    context.__exit__ = Mock(return_value=False)
    return context


@pytest.mark.parametrize(("status", "objective", "confidence", "expected"), [
    ("completed", "confirm", 0.99, "confirmed"),
    ("completed", "confirm", 0.51, "provisional"),
    ("completed", "reschedule", 0.99, "provisional"),
    ("completed", "human", 0.99, "provisional"),
    ("no-answer", None, None, "provisional"),
])
def test_bolna_outcome_updates_firstgear_once(db, world, api, status, objective, confidence, expected):
    ab = reserve(db, world)
    agent_result = {"id": EXECUTION, "agent_id": AGENT,
                    "extracted_data": {"FirstGear Booking": {"Lesson outcome": {
                        "objective": objective, "confidence": confidence,
                    }}}}
    api.open.side_effect = [
        response({"execution_id": EXECUTION, "status": "queued"}),
        response({**agent_result, "status": "call-disconnected"}),
        response({**agent_result, "status": status}),
    ]
    service.tick(db, world.now)
    call = db.scalar(select(AutoCall))
    assert call.status == "placed" and call.provider_ref == f"bolna:{EXECUTION}"
    service.tick(db, world.now + timedelta(seconds=30))
    assert ab.status == "provisional" and call.status == "placed"
    service.tick(db, world.now + timedelta(seconds=60))
    service.tick(db, world.now + timedelta(seconds=90))
    assert ab.status == expected
    assert call.status == ("done" if expected == "confirmed" else "fallback")
    assert len(db.scalars(select(Call)).all()) == (0 if expected == "confirmed" else 1)
    assert [entry.args[0].get_method() for entry in api.open.call_args_list] == ["POST", "GET", "GET"]
    request = api.open.call_args_list[0].args[0]
    payload = json.loads(request.data)
    assert request.full_url == "https://api.bolna.ai/call"
    assert payload["agent_id"] == AGENT and payload["recipient_phone_number"] == RECIPIENT
    assert payload["user_data"]["pickup"] == "School"
    assert payload["user_data"]["lesson_start_ist"].endswith("+05:30")


def test_bolna_failures_dont_redial_after_an_uncertain_submission(db, world, api):
    reserve(db, world)
    api.open.side_effect = URLError("sensitive provider detail")
    service.tick(db, world.now)
    service.tick(db, world.now + timedelta(minutes=20))
    call = db.scalar(select(AutoCall))
    assert call.status == "fallback" and call.attempts == 1
    assert "sensitive" not in call.last_error
    assert api.open.call_count == 1


def test_bolna_recovers_an_interrupted_dispatch_without_redialling(db, world, api):
    reserve(db, world)
    call = db.scalar(select(AutoCall))
    call.status, call.provider_ref = "placed", bolna.DISPATCHING
    db.commit()
    service.tick(db, world.now)
    assert call.status == "fallback"
    api.open.assert_not_called()


def test_bolna_test_recipient_and_consent_are_required(db, world, api, monkeypatch):
    reserve(db, world)
    monkeypatch.setenv("BOLNA_TEST_RECIPIENT", "+919876543211")
    service.tick(db, world.now)
    assert db.scalar(select(AutoCall)).status == "fallback"
    api.open.assert_not_called()


def test_consent_withdrawn_before_bolna_finishes_blocks_booking_confirmation(db, world, api):
    ab = reserve(db, world)
    api.open.return_value = response({"execution_id": EXECUTION})
    service.tick(db, world.now)
    service.set_consent(db, world.student.id, opted_in=True, call_consent=False)
    db.commit()
    service.tick(db, world.now + timedelta(minutes=1))
    assert ab.status == "provisional"
    assert db.scalar(select(AutoCall)).status == "fallback"
    assert api.open.call_count == 1
