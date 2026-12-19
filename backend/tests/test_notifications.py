"""Test Issue #26: notification centre, deduplication, rollback safety and replaceable external adapters."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.modules.notifications.models  # noqa: F401
from app.api.learning import UserRole
from learning_auth import create_access_token, learning_session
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
from app.modules.notifications.schemas import ExternalChannel, NotificationCreate, NotificationEventType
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
def client(learning_session, db_session_factory):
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
