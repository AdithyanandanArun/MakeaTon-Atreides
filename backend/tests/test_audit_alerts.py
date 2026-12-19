"""Regression tests for callbacks, reminder recipients and worker retries."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import test_notifications as base
from learning_auth import learning_session  # noqa: F401
from sqlalchemy import select

from app.api.learning import UserRole
from app.integrations.notifications import adapter_registry
from app.modules.billing.models import Invoice
from app.modules.identity.models import Account, OperationsAccount, Role
from app.modules.licensing.models import Application, IssuedLicence
from app.modules.notifications import worker
from app.modules.notifications.models import (
    EventReceipt,
    Notification,
    NotificationDelivery,
    Preference,
)
from app.modules.notifications.schemas import NotificationCreate
from app.modules.notifications.service import dispatch_pending, stage_notification
from app.modules.scheduling.models import Booking, SchedulingEvent
from app.modules.scheduling.special import SpecialSession
from app.modules.students.models import Student

client = base.client
db_session_factory = base.db_session_factory

NOW = datetime(2030, 1, 1, 12, tzinfo=UTC)
CALLS = "/api/v1/notifications/calls"


def booking(key, start, **kwargs):
    return Booking(
        id=key,
        student_id=1,
        instructor_id=2,
        category="four_wheeler",
        vehicle_id=1,
        kind="practical",
        start_at=start,
        end_at=start + timedelta(minutes=30),
        **kwargs,
    )


@pytest.fixture
def school(db_session_factory):
    with db_session_factory.begin() as db:
        for uid, role in enumerate(
            ("student", "instructor", "manager", "staff", "staff"), 1
        ):
            db.add(OperationsAccount(id=uid, name=role, role=role, active=uid != 5))
        db.add(Student(id=1, phone="9876543210"))
    return db_session_factory


def test_callback_due_boundary_cancelled_and_restart(client, school):
    learner = base._auth("1", UserRole.STUDENT)
    manager = base._auth("3", UserRole.MANAGER)
    data = {"purpose": "callback", "scheduled_at": NOW.isoformat()}
    assert (
        client.post(
            CALLS, headers=learner, json={**data, "scheduled_at": "2030-01-01T12:00"}
        ).status_code
        == 422
    )
    due = client.post(CALLS, headers=learner, json=data)
    assert due.status_code == 201
    other = client.post(
        CALLS,
        headers=manager,
        json={"student_id": 1, "purpose": "reminder", "scheduled_at": NOW.isoformat()},
    )
    assert other.status_code == 201
    assert (
        client.patch(
            f"{CALLS}/{other.json()['id']}",
            headers=manager,
            json={"status": "cancelled", "outcome": "Already resolved"},
        ).status_code
        == 200
    )
    with school.begin() as db:
        worker.process_calls(db, NOW - timedelta(seconds=1))
        assert db.scalar(select(Notification)) is None
    for _ in range(2):
        with school.begin() as db:
            worker.process_calls(db, NOW)
    with school() as db:
        assert sorted(
            (n.recipient_user_id, n.payload["call_id"])
            for n in db.scalars(select(Notification))
        ) == [("3", due.json()["id"]), ("4", due.json()["id"])]


def test_callback_retry_creates_one_due_task(client, school):
    headers = {**base._auth("1", UserRole.STUDENT), "Idempotency-Key": "callback-001"}
    data = {"purpose": "callback", "scheduled_at": NOW.isoformat()}
    for _ in range(2):
        client.post(CALLS, headers=headers, json=data).raise_for_status()
    with school.begin() as db:
        worker.process_calls(db, NOW)
        recipients = sorted(db.scalars(select(Notification.recipient_user_id)))
    assert recipients == ["3", "4"]


def test_immediate_callback_body_key_conflicts_and_creator_scope(client, school):
    learner = base._auth("1", UserRole.STUDENT)
    manager = base._auth("3", UserRole.MANAGER)
    data = {"purpose": "callback", "idempotency_key": "immediate-1"}
    first = client.post(CALLS, headers=learner, json=data)
    assert first.status_code == 201
    assert client.post(CALLS, headers=learner, json=data).json() == first.json()
    changed = {**data, "scheduled_at": NOW.isoformat()}
    assert client.post(CALLS, headers=learner, json=changed).status_code == 409
    mismatch = {**learner, "Idempotency-Key": "another-key"}
    assert client.post(CALLS, headers=mismatch, json=data).status_code == 422
    other = client.post(CALLS, headers=manager, json={**data, "student_id": 1})
    assert other.status_code == 201 and other.json()["id"] != first.json()["id"]


def test_local_midnight_and_invoice_filters_across_restarts(school):
    cutoff = datetime(2030, 1, 2, 18, 30, tzinfo=UTC)  # 3 January, 00:00 IST
    with school.begin() as db:
        db.add_all(
            [
                booking(1, cutoff - timedelta(minutes=30)),
                booking(2, cutoff),
                booking(3, NOW + timedelta(hours=1), status="cancelled"),
                booking(4, NOW),
            ]
        )
        for key, status, due in [
            (1, "unpaid", NOW),
            (2, "partially_paid", NOW),
            (3, "paid", NOW),
            (4, "unpaid", cutoff),
        ]:
            db.add(
                Invoice(
                    id=key,
                    invoice_number=str(key),
                    student_id=1,
                    course_id=1,
                    course_name="Course",
                    category="four_wheeler",
                    subtotal=100,
                    total_amount=100,
                    total_lessons=1,
                    created_by_id=3,
                    status=status,
                    due_at=due,
                )
            )
    for _ in range(2):
        with school.begin() as db:
            worker.reminders(db, NOW)
    with school() as db:
        rows = db.scalars(select(Notification)).all()
        assert sorted(
            (
                n.event_type,
                n.recipient_user_id,
                n.payload.get("booking_id", n.payload.get("invoice_id")),
            )
            for n in rows
        ) == [
            ("lesson_reminder", "1", 1),
            ("lesson_reminder", "2", 1),
            ("payment_reminder", "1", 1),
            ("payment_reminder", "1", 2),
        ]


def test_only_current_journey_state_survives_rollback_and_replay(school):
    with school.begin() as db:
        db.add(booking(1, NOW, journey_state="arrived"))
        for state in ("en_route", "arrived"):
            db.add(
                SchedulingEvent(
                    booking_id=1, student_id=1, event_type=f"lesson.journey.{state}"
                )
            )
    with school() as db:
        worker.process_events(db)
        db.rollback()
    with school() as db:
        assert db.scalar(select(EventReceipt)) is None
        assert db.scalar(select(Notification)) is None
    for _ in range(2):
        with school.begin() as db:
            worker.process_events(db)
    with school() as db:
        assert len(db.scalars(select(EventReceipt)).all()) == 2
        note = db.scalars(select(Notification)).one()
        assert note.recipient_user_id == "1" and "arrived" in note.body


def test_provider_failure_backoff_and_inbox_survival(client, school):
    class Offline:
        channel = "sms"
        provider_name = "fake"
        is_enabled = True

        def send(self, message):
            raise RuntimeError("private gateway detail")

    adapter_registry.register(Offline())
    with school.begin() as db:
        stage_notification(
            db,
            NotificationCreate(
                recipient_user_id="1",
                event_type="lesson_booking",
                title="Lesson",
                body="Schedule updated",
                channels=["sms", "sms"],
            ),
        )
        start = db.scalars(select(NotificationDelivery)).one().next_attempt_at
    for minute in (0, 1, 3, 7, 15):
        due = start + timedelta(minutes=minute)
        with school.begin() as db:
            assert dispatch_pending(db, now=due - timedelta(seconds=1)) == 0
            assert dispatch_pending(db, now=due) == 1
    with school.begin() as db:
        assert dispatch_pending(db, now=start + timedelta(days=1)) == 0
        row = db.scalars(select(NotificationDelivery)).one()
        assert row.attempts == 5 and row.next_attempt_at is None
        assert [item["status"] for item in row.history] == ["failed"] * 5
    response = client.get(
        "/api/v1/notifications", headers=base._auth("1", UserRole.STUDENT)
    )
    assert response.json()["items"][0]["deliveries"][0]["status"] == "failed"
    assert "private gateway detail" not in response.text


def test_learner_expiry_reaches_responsible_staff(school):
    owner = uuid4()
    with school.begin() as db:
        db.add(
            Account(
                id=owner,
                operations_id=4,
                email="staff@example.com",
                display_name="Staff",
                role=Role.TECHNICAL_STAFF,
                password_hash="unused",
            )
        )
        db.add(
            Application(
                id=1,
                student_id=1,
                responsible_id=owner,
                category="four_wheeler",
                kind="learner",
                status="issued",
            )
        )
        db.add(
            IssuedLicence(
                application_id=1,
                document_id=uuid4(),
                verified_by=owner,
                number="LL1",
                valid_from=NOW.date(),
                valid_until=NOW.date() + timedelta(days=14),
            )
        )
    with school.begin() as db:
        worker.reminders(db, NOW)
        assert {"1", "4"} <= set(db.scalars(select(Notification.recipient_user_id)))


@pytest.mark.parametrize("kind", ["simulator", "theory"])
def test_next_day_special_session_reminder(school, kind):
    with school.begin() as db:
        for session_id, status in enumerate(("reserved", "cancelled", "completed"), 1):
            db.add(SpecialSession(
                id=session_id, student_id=1, course_enrolment_id=1, session_type=kind,
                start_at=NOW + timedelta(days=1), end_at=NOW + timedelta(hours=25),
                status=status,
            ))
        db.add(Preference(user_id=1, lesson_reminders=False))
    with school.begin() as db:
        worker.reminders(db, NOW)
        assert db.scalar(select(Notification)) is None
        db.get(Preference, 1).lesson_reminders = True
    for _ in range(2):
        with school.begin() as db:
            worker.reminders(db, NOW)
    with school() as db:
        note = db.scalars(select(Notification)).one()
        assert note.recipient_user_id == "1" and note.event_type == "lesson_reminder"
        assert note.payload["special_session_id"] == 1 and kind.title() in note.body


def test_worker_cadence_and_failure_isolation(monkeypatch, school):
    from collections import Counter

    runs = Counter()

    def failing_events(db):
        runs["events"] += 1
        if runs["events"] == 1:
            raise RuntimeError("synthetic batch failure")

    class Clock(datetime):
        instant = datetime(2030, 1, 1, tzinfo=UTC)

        @classmethod
        def now(cls, tz=None):
            return cls.instant.astimezone(tz)

    monkeypatch.setattr(worker, "datetime", Clock)

    def tick(seconds):
        assert seconds == 10
        Clock.instant += timedelta(seconds=seconds)
        if runs["dispatch"] >= 91:
            raise StopIteration

    monkeypatch.setattr(worker, "SessionLocal", school)
    monkeypatch.setattr(worker, "process_events", failing_events)
    monkeypatch.setattr(
        worker, "dispatch_pending", lambda db: runs.update(["dispatch"])
    )
    monkeypatch.setattr(worker, "process_calls", lambda db, now: runs.update(["calls"]))
    monkeypatch.setattr(worker, "reminders", lambda db, now: runs.update(["reminders"]))
    monkeypatch.setattr(worker, "sleep", tick)
    with pytest.raises(StopIteration):
        worker.run()
    assert runs == {"events": 92, "dispatch": 91, "calls": 16, "reminders": 2}
