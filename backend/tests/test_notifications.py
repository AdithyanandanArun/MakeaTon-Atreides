"""Test Issue #26: notification centre, deduplication, rollback safety and replaceable external adapters."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from learning_auth import (
    create_access_token,
    learning_session,  # noqa: F401 - pytest fixture
)
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.modules.notifications.models
from app.api.learning import UserRole
from app.db.base import Base
from app.db.session import get_db
from app.integrations.notifications import (
    DeliveryMessage,
    DeliveryResult,
    NotificationAdapterRegistry,
    adapter_registry,
)
from app.main import app
from app.modules.notifications.models import Notification
from app.modules.notifications.schemas import (
    ExternalChannel,
    NotificationCreate,
    NotificationEventType,
)
from app.modules.notifications.service import stage_notification


@pytest.fixture()
def db_session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        yield TestingSession
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


@pytest.fixture()
def client(db_session_factory, request):
    request.getfixturevalue("learning_session")
    def override_get_db():
        with db_session_factory() as session:
            yield session

    adapter_registry.reset_defaults()
    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)
        adapter_registry.reset_defaults()


def _auth(user_id: str, role: UserRole) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token(user_id=user_id, role=role)}"}


def test_notification_centre_deduplication_and_user_isolation(client: TestClient):
    manager = _auth("mgr-1", UserRole.MANAGER)
    stu1 = _auth("stu-1", UserRole.STUDENT)
    stu2 = _auth("stu-2", UserRole.STUDENT)

    # Students cannot emit system events directly
    assert (
        client.post(
            "/api/v1/notifications/events",
            headers=stu1,
            json={
                "recipient_user_id": "stu-1",
                "event_type": "payment_reminder",
                "title": "Due",
                "body": "Pay now",
            },
        ).status_code
        == 403
    )

    # Emit payment reminder with dedupe_key + optional channels (default no-op adapters -> skipped)
    payload = {
        "recipient_user_id": "stu-1",
        "event_type": "payment_reminder",
        "title": "Installment Reminder",
        "body": "Your second installment of Rs. 2500 is due tomorrow.",
        "payload": {"invoice_id": "inv-42", "action_url": "/billing"},
        "dedupe_key": "payment-reminder:stu-1:inv-42:2026-12-20",
        "channels": ["email", "whatsapp"],
    }
    first = client.post("/api/v1/notifications/events", headers=manager, json=payload)
    assert first.status_code == 201
    first_data = first.json()
    assert first_data["deduplicated"] is False
    assert len(first_data["notification"]["deliveries"]) == 2
    assert {d["status"] for d in first_data["notification"]["deliveries"]} == {"skipped"}

    # Re-emitting with same dedupe_key prevents duplicate reminders
    second = client.post("/api/v1/notifications/events", headers=manager, json=payload)
    assert second.status_code == 201
    assert second.json()["deduplicated"] is True
    assert second.json()["notification"]["id"] == first_data["notification"]["id"]

    # Emit a second distinct event (instructor reassignment)
    reassign = client.post(
        "/api/v1/notifications/events",
        headers=manager,
        json={
            "recipient_user_id": "stu-1",
            "event_type": "instructor_reassignment",
            "title": "Instructor Reassigned",
            "body": "Meera Nair will take your 8:00 AM slot tomorrow.",
            "payload": {"booking_id": "bk-7", "new_instructor_id": "inst-b"},
        },
    )
    assert reassign.status_code == 201

    # stu-1 sees 2 unread notifications; stu-2 sees 0 and cannot mark stu-1's read
    assert client.get("/api/v1/notifications/unread-count", headers=stu1).json() == {"unread_count": 2}
    assert client.get("/api/v1/notifications/unread-count", headers=stu2).json() == {"unread_count": 0}
    notif_id = first_data["notification"]["id"]
    assert client.patch(f"/api/v1/notifications/{notif_id}/read", headers=stu2).status_code == 403

    # stu-1 marks one read then marks all read
    read_one = client.patch(f"/api/v1/notifications/{notif_id}/read", headers=stu1)
    assert read_one.status_code == 200
    assert read_one.json()["is_read"] is True
    assert client.get("/api/v1/notifications/unread-count", headers=stu1).json() == {"unread_count": 1}

    read_all = client.post("/api/v1/notifications/read-all", headers=stu1)
    assert read_all.status_code == 200
    assert read_all.json() == {"marked_read": 1}
    assert client.get("/api/v1/notifications/unread-count", headers=stu1).json() == {"unread_count": 0}


def test_rollback_prevents_in_app_and_external_notifications_and_adapters_replaceable(
    db_session_factory,
):
    sent_messages: list[DeliveryMessage] = []

    class FakeSmsAdapter:
        channel = "sms"
        provider_name = "test_sms_gateway"
        is_enabled = True

        def send(self, message: DeliveryMessage) -> DeliveryResult:
            sent_messages.append(message)
            return DeliveryResult(
                channel="sms",
                provider=self.provider_name,
                status="sent",
                detail="Delivered in test",
            )

    registry = NotificationAdapterRegistry()
    registry.register(FakeSmsAdapter())

    # 1. Stage notification inside a transaction that ROLLS BACK -> zero DB rows & zero SMS calls!
    with db_session_factory() as session:
        stage_notification(
            session,
            NotificationCreate(
                recipient_user_id="stu-9",
                event_type=NotificationEventType.LESSON_BOOKING,
                title="Booking Confirmed",
                body="This booking failed mid-transaction and rolled back.",
                dedupe_key="booking-confirmed:bk-999",
                channels=[ExternalChannel.SMS],
            ),
            registry=registry,
        )
        session.rollback()

    assert len(sent_messages) == 0
    with db_session_factory() as session:
        rows = session.scalars(select(Notification).where(Notification.recipient_user_id == "stu-9")).all()
        assert rows == []

    # 2. Now commit cleanly -> DB row persists AND custom SMS adapter fires post-commit!
    with db_session_factory() as session:
        notif, deduped = stage_notification(
            session,
            NotificationCreate(
                recipient_user_id="stu-9",
                event_type=NotificationEventType.LESSON_BOOKING,
                title="Booking Confirmed",
                body="Your 4W lesson is confirmed for 09:00.",
                dedupe_key="booking-confirmed:bk-999",
                channels=[ExternalChannel.SMS, ExternalChannel.WHATSAPP],
            ),
            registry=registry,
        )
        assert deduped is False
        session.commit()
        notif_id = notif.id

    assert len(sent_messages) == 1
    assert sent_messages[0].notification_id == notif_id
    with db_session_factory() as session:
        persisted = session.get(Notification, notif_id)
        assert persisted is not None
        statuses = {d.channel: d.status for d in persisted.deliveries}
        assert statuses == {"sms": "sent", "whatsapp": "skipped"}


def test_callback_privacy_consent_and_repeat_outcomes(client, db_session_factory):
    from datetime import UTC, datetime

    from app.modules.identity.models import OperationsAccount
    from app.modules.notifications.worker import process_calls
    from app.modules.students.models import Student

    with db_session_factory.begin() as db:
        db.add_all([OperationsAccount(id=1, name="Learner", role="student"),
                    OperationsAccount(id=2, name="Staff", role="manager")])
        db.add(Student(id=1, phone="9876543210"))
    student = _auth("1", UserRole.STUDENT)
    staff = _auth("2", UserRole.MANAGER)
    other = _auth("3", UserRole.STUDENT)
    parent = _auth("5", UserRole.PARENT)
    coach = {"Authorization": "Bearer " + create_access_token(
        user_id="4", role=UserRole.INSTRUCTOR, assigned_students=frozenset({"3"}))}
    path = "/api/v1/notifications/calls"
    assert client.post(path, headers=other, json={"purpose": "callback", "student_id": 1}).status_code == 403
    response = client.post(path, headers=student, json={"purpose": "callback"})
    assert response.status_code == 201, response.text
    assert response.json()["phone"] is None
    call_path = path + "/" + response.json()["id"]
    assert client.get(path, headers=other).json() == []
    assert client.get(path, headers=parent).status_code == 403
    assert client.post(path, headers=parent, json={"purpose": "callback", "student_id": 1}).status_code == 403
    assert client.get("/api/v1/notifications", headers=parent).json()["items"] == []
    assert client.get(path, headers=coach).json() == []
    row = client.get(path, headers=staff).json()[0]
    assert row["phone"] == "+919876543210"
    assert row["whatsapp_url"] is None
    for _ in range(2):
        with db_session_factory.begin() as db:
            process_calls(db, datetime.now(UTC))
    assert client.get("/api/v1/notifications/unread-count", headers=staff).json() == {"unread_count": 1}
    prefs = "/api/v1/notifications/preferences"
    assert client.get(prefs, headers=student).json() == {"whatsapp": False, "lesson_reminders": True}
    assert client.put(prefs, headers=student, json={"whatsapp": True}).status_code == 200
    assert client.get(path, headers=staff).json()[0]["whatsapp_url"].startswith("https://wa.me/919876543210?")
    data = {"status": "failed", "outcome": "Busy tone"}
    assert client.patch(call_path, headers=coach, json=data).status_code == 404
    assert client.patch(call_path, headers=student, json=data).status_code == 403
    for _ in range(2):
        assert client.patch(call_path, headers=staff, json=data).json()["outcome"] == "Busy tone"
    assert client.get(path, headers=student).json()[0]["outcome"] is None
    data["status"] = "completed"
    assert client.patch(call_path, headers=staff, json=data).status_code == 409


def test_delivery_worker_retry_and_consent_withdrawal(client, db_session_factory):
    from datetime import UTC, datetime, timedelta

    from app.modules.notifications.models import NotificationDelivery, Preference
    from app.modules.notifications.service import dispatch_pending

    class Gateway:
        provider_name = "test"
        channel = "whatsapp"
        is_enabled = True
        sends = 0

        def send(self, message):
            self.sends += 1
            raise RuntimeError("sensitive vendor response")

    adapter = Gateway()
    adapter_registry.register(adapter)
    with db_session_factory.begin() as db:
        db.add(Preference(user_id=7, whatsapp=True))
    with db_session_factory.begin() as db:
        stage_notification(db, NotificationCreate(
            recipient_user_id="7", event_type="lesson_booking", title="Booking", body="Review",
            dedupe_key="lesson-7", channels=["whatsapp"]))
    assert not adapter.sends
    now = datetime.now(UTC)
    with db_session_factory.begin() as db:
        assert dispatch_pending(db, now=now) == 1
    with db_session_factory.begin() as db:
        assert dispatch_pending(db, now=now) == 0
        db.get(Preference, 7).whatsapp = False
    with db_session_factory.begin() as db:
        assert dispatch_pending(db, now=now + timedelta(minutes=2)) == 1
    with db_session_factory.begin() as db:
        row = db.scalar(select(NotificationDelivery))
        assert row.next_attempt_at is None
        assert [r["status"] for r in row.history] == ["failed", "skipped"]
        assert adapter.sends == 1


def test_lesson_reminders_and_scheduling_receipts(db_session_factory, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from app.modules.notifications import worker
    from app.modules.notifications.models import Preference
    from app.modules.scheduling.models import Booking, SchedulingEvent

    now = datetime.now(UTC)
    with db_session_factory.begin() as db:
        db.add(Preference(user_id=8, lesson_reminders=False))
        db.add(Booking(id=6, student_id=7, instructor_id=8, category="four_wheeler", vehicle_id=1,
                       kind="practical", start_at=now+timedelta(days=1), end_at=now+timedelta(hours=25)))
        db.add(SchedulingEvent(booking_id=6, student_id=7, event_type="booking.confirmed"))
    monkeypatch.setattr(worker, "SessionLocal", db_session_factory)
    for _ in range(2):
        worker.run(once=True)
    with db_session_factory() as db:
        rows = db.scalars(select(Notification)).all()
        assert sorted((n.recipient_user_id, n.event_type) for n in rows) == [
            ("7", "lesson_reminder"), ("8", "lesson_booking")]
