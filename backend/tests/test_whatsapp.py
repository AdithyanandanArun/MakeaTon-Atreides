"""WhatsApp Business Cloud API integration, exercised without network access."""
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401  (register every model on the metadata)
from app.api.learning import AuthenticatedUser, UserRole, get_current_user
from app.db.base import Base
from app.db.session import get_db
from app.integrations import whatsapp as wa
from app.integrations.notifications import (
    DeliveryMessage,
    NotificationAdapterRegistry,
    adapter_registry,
)
from app.modules.enquiries.models import Enquiry, EnquiryEvent
from app.modules.identity.models import OperationsAccount as Account
from app.modules.notifications import service
from app.modules.notifications.models import NotificationDelivery, Preference
from app.modules.notifications.schemas import NotificationCreate
from app.modules.notifications.whatsapp import router
from app.modules.students.models import Student

SECRET = "app-secret-for-tests"
VERIFY = "verify-token-for-tests"
ENV = ("WHATSAPP_ENABLED", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_ACCESS_TOKEN", "WHATSAPP_TEMPLATE_NAME",
       "WHATSAPP_APP_SECRET", "WHATSAPP_VERIFY_TOKEN", "WHATSAPP_GRAPH_VERSION")


class FakeResponse:
    status = 200

    def __init__(self, body=b'{"messages":[{"id":"wamid.TEST123"}]}'):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        return self.body[:limit]


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.sent, self.response, self.error = [], response or FakeResponse(), error

    def open(self, request, timeout):
        self.sent.append((request.full_url, dict(request.header_items()), json.loads(request.data)))
        if self.error:
            raise self.error
        return self.response


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in ENV:
        monkeypatch.delenv(key, raising=False)
    adapter_registry.reset_defaults()
    yield
    adapter_registry.reset_defaults()


def configure(monkeypatch, template=None):
    monkeypatch.setenv("WHATSAPP_ENABLED", "true")
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1234567890")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "EAAtoken")
    monkeypatch.setenv("WHATSAPP_APP_SECRET", SECRET)
    monkeypatch.setenv("WHATSAPP_VERIFY_TOKEN", VERIFY)
    if template:
        monkeypatch.setenv("WHATSAPP_TEMPLATE_NAME", template)


@pytest.fixture
def world():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        manager = Account(name="Manager", email="m@example.test", role="manager", active=True)
        learner = Account(name="Learner", email="l@example.test", role="student", active=True)
        other = Account(name="Other", email="o@example.test", role="student", active=True)
        db.add_all([manager, learner, other])
        db.flush()
        db.add_all([Student(id=learner.id, phone="98765 43210"), Student(id=other.id, phone="+91 91234 56789")])
        db.add(Preference(user_id=learner.id, whatsapp=True))
        db.commit()
        ids = {"manager": manager.id, "learner": learner.id, "other": other.id}
    actor = {"role": UserRole.MANAGER}

    def database_override():
        with factory() as session:
            yield session

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = database_override
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        user_id=str(ids["manager"]), role=actor["role"])
    yield TestClient(app), factory, ids, actor
    Base.metadata.drop_all(engine)
    engine.dispose()


def signed(body: dict) -> tuple[bytes, dict]:
    raw = json.dumps(body).encode()
    return raw, {"Content-Type": "application/json",
                 "X-Hub-Signature-256": "sha256=" + hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()}


def inbound(message_id="wamid.IN1", sender="919988776655", text="Hi, I want driving lessons", statuses=None):
    value = {"messaging_product": "whatsapp", "metadata": {"display_phone_number": "15550001111"},
             "contacts": [{"wa_id": sender, "profile": {"name": "Asha"}}],
             "messages": [{"id": message_id, "from": sender, "timestamp": "1797700000", "type": "text",
                           "text": {"body": text}}]}
    if statuses is not None:
        value = {"messaging_product": "whatsapp", "statuses": statuses}
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": value}]}]}


# ---- configuration and client -------------------------------------------------------------------
def test_disabled_by_default_and_rejects_bad_config(monkeypatch):
    assert wa.WhatsAppConfig.from_env() is None
    assert wa.register_from_env(adapter_registry) is False
    assert adapter_registry.get("whatsapp").is_enabled is False
    configure(monkeypatch)
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "../evil")
    assert wa.WhatsAppConfig.from_env() is None
    monkeypatch.setenv("WHATSAPP_PHONE_NUMBER_ID", "1234567890")
    monkeypatch.setenv("WHATSAPP_ACCESS_TOKEN", "bad\ntoken")
    assert wa.WhatsAppConfig.from_env() is None


@pytest.mark.parametrize("raw,expected", [
    ("98765 43210", "919876543210"), ("+91 98765-43210", "919876543210"), ("098765 43210", "919876543210"),
    ("+1 415 555 0100", "14155550100"), ("12345", None), ("", None), (None, None),
])
def test_number_normalisation(raw, expected):
    assert wa.normalize_number(raw) == expected


def test_text_and_template_requests_match_graph_contract(monkeypatch):
    configure(monkeypatch, template="firstgear_update")
    opener = FakeOpener()
    client = wa.configured_client(opener)
    assert client.send_template("919876543210", ["Lesson\nreminder", "Tomorrow   at\t7 AM"]) == "wamid.TEST123"
    url, headers, payload = opener.sent[0]
    assert url == "https://graph.facebook.com/v21.0/1234567890/messages"
    assert headers["Authorization"] == "Bearer EAAtoken"
    params = payload["template"]["components"][0]["parameters"]
    assert payload["template"]["name"] == "firstgear_update" and payload["to"] == "919876543210"
    assert [p["text"] for p in params] == ["Lesson reminder", "Tomorrow at 7 AM"]
    client.send_text("919876543210", "hello")
    assert opener.sent[1][2]["text"] == {"preview_url": False, "body": "hello"}


def test_graph_errors_are_generic_and_never_echo_tokens(monkeypatch):
    configure(monkeypatch)
    body = json.dumps({"error": {"code": 131047, "message": "EAAtoken echoed"}}).encode()
    error = HTTPError("u", 400, "bad", {}, None)
    error.read = lambda limit=None: body
    adapter = wa.WhatsAppChannelAdapter(wa.configured_client(FakeOpener(error=error)))
    result = adapter.send(DeliveryMessage("n1", "1", "whatsapp", "callback", "T", "B", to="919876543210"))
    assert result.status == "failed" and "131047" in result.detail and "EAAtoken" not in result.detail
    bad = wa.WhatsAppChannelAdapter(wa.configured_client(FakeOpener(FakeResponse(b'{"messages":[]}'))))
    assert bad.send(DeliveryMessage("n1", "1", "whatsapp", "callback", "T", "B", to="91987")).status == "failed"
    assert adapter.send(DeliveryMessage("n1", "1", "whatsapp", "callback", "T", "B")).status == "skipped"


# ---- notification delivery ----------------------------------------------------------------------
def test_consenting_learner_gets_whatsapp_for_lesson_events_only(world, monkeypatch):
    _, factory, ids, _ = world
    configure(monkeypatch)
    opener = FakeOpener()
    registry = NotificationAdapterRegistry()
    registry.register(wa.WhatsAppChannelAdapter(wa.configured_client(opener)))
    monkeypatch.setattr(service, "adapter_registry", registry)
    with factory() as db:
        for uid, event in ((ids["learner"], "lesson_reminder"), (ids["other"], "lesson_reminder"),
                           (ids["learner"], "fleet_alert")):
            service.stage_notification(db, NotificationCreate(
                recipient_user_id=str(uid), event_type=event, title="Lesson tomorrow", body="7 AM at the school."))
        db.commit()
        rows = db.scalars(select(NotificationDelivery)).all()
        assert len(rows) == 1 and rows[0].status == "pending"  # no consent / not a WhatsApp event: in-app only
        assert service.dispatch_pending(db, registry, now=datetime.now(UTC) + timedelta(seconds=1)) == 1
        db.commit()
        row = db.scalars(select(NotificationDelivery)).one()
        assert row.status == "sent" and row.detail == "wamid:wamid.TEST123"
    assert opener.sent[0][2]["to"] == "919876543210"


def test_missing_number_and_withdrawn_consent_skip_without_network(world, monkeypatch):
    _, factory, ids, _ = world
    configure(monkeypatch)
    opener = FakeOpener()
    registry = adapter_registry
    registry.register(wa.WhatsAppChannelAdapter(wa.configured_client(opener)))
    with factory() as db:
        db.get(Student, ids["learner"]).phone = "123"
        service.stage_notification(db, NotificationCreate(
            recipient_user_id=str(ids["learner"]), event_type="callback", title="Hello", body="Body",
            channels=["whatsapp"]), registry=None)
        db.commit()
        service.dispatch_pending(db, registry, now=datetime.now(UTC) + timedelta(seconds=1))
        db.commit()
        assert db.scalars(select(NotificationDelivery.detail)).one() == "No WhatsApp number on file."
    assert opener.sent == []


# ---- webhook ------------------------------------------------------------------------------------
def test_subscription_handshake(world, monkeypatch):
    client, *_ = world
    assert client.get("/integrations/whatsapp/webhook", params={
        "hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "42"}).status_code == 403
    configure(monkeypatch)
    ok = client.get("/integrations/whatsapp/webhook", params={
        "hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1158201444"})
    assert ok.status_code == 200 and ok.text == "1158201444"
    assert client.get("/integrations/whatsapp/webhook", params={
        "hub.mode": "subscribe", "hub.verify_token": "wrong", "hub.challenge": "1"}).status_code == 403


def test_signed_message_creates_one_enquiry_and_sends_one_welcome(world, monkeypatch):
    client, factory, *_ = world
    event = inbound()
    event["entry"][0]["changes"][0]["value"]["metadata"]["phone_number_id"] = "1234567890"
    raw, headers = signed(event)
    assert client.post("/integrations/whatsapp/webhook", content=raw, headers=headers).status_code == 503
    configure(monkeypatch)
    opener = FakeOpener()
    sender = wa.configured_client(opener)
    monkeypatch.setattr(wa, "configured_client", lambda: sender)
    assert client.post("/integrations/whatsapp/webhook", content=raw,
                       headers={**headers, "X-Hub-Signature-256": "sha256=" + "0" * 64}).status_code == 401
    first = client.post("/integrations/whatsapp/webhook", content=raw, headers=headers)
    assert first.status_code == 200 and first.json()["created"] == 1
    assert client.post("/integrations/whatsapp/webhook", content=raw, headers=headers).json()["created"] == 0
    message = event["entry"][0]["changes"][0]["value"]["messages"][0]
    message.update(id="wamid.IN2", text={"body": "Also scooter?"})
    raw2, headers2 = signed(event)
    assert client.post("/integrations/whatsapp/webhook", content=raw2, headers=headers2).json()["duplicates"] == 1
    with factory() as db:
        enquiry = db.scalars(select(Enquiry)).one()
        assert (enquiry.source, enquiry.name, enquiry.notes) == ("whatsapp", "Asha", "Hi, I want driving lessons")
        events = db.scalars(select(EnquiryEvent).where(EnquiryEvent.enquiry_id == enquiry.id)).all()
        assert len(events) == 3
        reply = next(row for row in events if row.direction == "outbound")
        assert reply.actor_id is None
    assert len(opener.sent) == 1
    payload = opener.sent[0][2]
    assert payload["to"] == "919988776655"
    assert "https://firstgear-a3cz.onrender.com" in payload["text"]["body"]


@pytest.mark.parametrize(("phone_number_id", "text", "attempts"), [
    ("1234567890", "Hi", 1),
    ("16505551111", "Sample from Meta", 0),
    ("1234567890", " STOP ", 0),
])
def test_welcome_keeps_enquiry_when_unsent(world, monkeypatch, phone_number_id, text, attempts):
    client, factory, *_ = world
    configure(monkeypatch)
    opener = FakeOpener(error=HTTPError("https://graph.facebook.com", 400, "Rejected", {}, None))
    sender = wa.configured_client(opener)
    monkeypatch.setattr(wa, "configured_client", lambda: sender)
    event = inbound(text=text)
    event["entry"][0]["changes"][0]["value"]["metadata"]["phone_number_id"] = phone_number_id
    raw, headers = signed(event)
    assert client.post("/integrations/whatsapp/webhook", content=raw, headers=headers).json()["created"] == 1
    assert client.post("/integrations/whatsapp/webhook", content=raw, headers=headers).json()["created"] == 0
    assert len(opener.sent) == attempts
    with factory() as db:
        assert db.scalars(select(EnquiryEvent.direction)).all() == ["inbound"]


def test_receipts_and_stop_opt_out(world, monkeypatch):
    client, factory, ids, _ = world
    configure(monkeypatch)
    registry = adapter_registry
    registry.register(wa.WhatsAppChannelAdapter(wa.configured_client(FakeOpener())))
    with factory() as db:
        service.stage_notification(db, NotificationCreate(
            recipient_user_id=str(ids["learner"]), event_type="callback", title="Hi", body="Body",
            channels=["whatsapp"]))
        db.commit()
        service.dispatch_pending(db, registry, now=datetime.now(UTC) + timedelta(seconds=1))
        db.commit()
    for state in ("delivered", "read"):
        raw, headers = signed(inbound(statuses=[{"id": "wamid.TEST123", "status": state}]))
        assert client.post("/integrations/whatsapp/webhook", content=raw, headers=headers).json()["receipts"] == 1
    raw, headers = signed(inbound(message_id="wamid.STOP", sender="919876543210", text=" stop "))
    assert client.post("/integrations/whatsapp/webhook", content=raw, headers=headers).json()["opted_out"] == 1
    with factory() as db:
        history = db.scalars(select(NotificationDelivery)).one().history
        assert [h["status"] for h in history][-2:] == ["delivered", "read"]
        assert db.get(Preference, ids["learner"]).whatsapp is False
        assert db.get(Preference, ids["other"]) is None


# ---- staff sends --------------------------------------------------------------------------------
def test_staff_send_requires_config_consent_and_office_role(world, monkeypatch):
    client, _factory, ids, actor = world
    body = {"student_id": ids["learner"], "text": "Your instructor is on the way."}
    assert client.post("/integrations/whatsapp/messages", json=body).status_code == 503
    configure(monkeypatch)
    wa.register_from_env(adapter_registry)
    assert client.post("/integrations/whatsapp/messages", json={**body, "student_id": ids["other"]}).status_code == 409
    queued = client.post("/integrations/whatsapp/messages", json=body)
    assert queued.status_code == 202 and queued.json()["status"] == "queued"
    assert client.post("/integrations/whatsapp/messages", json={"text": "hi there"}).status_code == 422
    actor["role"] = UserRole.STUDENT
    assert client.post("/integrations/whatsapp/messages", json=body).status_code == 403
    assert client.get("/integrations/whatsapp/status").status_code == 403
    actor["role"] = UserRole.INSTRUCTOR
    assert client.post("/integrations/whatsapp/messages", json=body).status_code == 403


def test_reply_to_whatsapp_enquiry_is_logged(world, monkeypatch):
    client, factory, *_ = world
    configure(monkeypatch)
    opener = FakeOpener()
    monkeypatch.setattr(wa, "configured_client", lambda opener_=None: wa.WhatsAppClient(
        wa.WhatsAppConfig.from_env(), opener))
    with factory() as db:
        enquiry = Enquiry(name="Asha", phone="919988776655", source="whatsapp")
        db.add(enquiry)
        db.commit()
        enquiry_id = enquiry.id
    sent = client.post("/integrations/whatsapp/messages", json={"enquiry_id": enquiry_id, "text": "Hi Asha!"})
    assert sent.status_code == 202 and sent.json() == {"status": "sent", "detail": None, "reference": "wamid.TEST123"}
    assert opener.sent[0][2]["to"] == "919988776655"
    status = client.get("/integrations/whatsapp/status").json()
    assert status["sending_enabled"] and status["webhook_ready"]
    with factory() as db:
        event = db.scalars(select(EnquiryEvent)).one()
        assert (event.direction, event.channel, event.summary) == ("outbound", "whatsapp", "Hi Asha!")


def test_rejected_reply_reports_safe_reason(world, monkeypatch):
    client, factory, *_ = world
    configure(monkeypatch)
    error = HTTPError("u", 401, "bad", {}, None)
    error.read = lambda limit=None: b'{"error":{"code":190,"message":"token EAAtoken expired"}}'
    monkeypatch.setattr(wa, "configured_client", lambda opener_=None: wa.WhatsAppClient(
        wa.WhatsAppConfig.from_env(), FakeOpener(error=error)))
    with factory() as db:
        enquiry = Enquiry(name="Asha", phone="919988776655", source="whatsapp")
        db.add(enquiry)
        db.commit()
        enquiry_id = enquiry.id
    rejected = client.post("/integrations/whatsapp/messages", json={"enquiry_id": enquiry_id, "text": "Hi!"})
    assert rejected.status_code == 409 and "code 190" in rejected.text and "EAAtoken" not in rejected.text
    with factory() as db:
        assert db.scalars(select(EnquiryEvent)).all() == []
