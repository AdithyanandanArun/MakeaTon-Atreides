"""Auto-booking and confirmation calls on SQLite with the real scheduling and billing services."""
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dependencies import operations_user
from app.db.base import Base
from app.db.session import get_db
from app.modules.automation import models as automation_models  # noqa: F401
from app.modules.automation import provider, service
from app.modules.automation.models import AutoBooking, AutoCall, AutoSetting
from app.modules.automation.router import router
from app.modules.billing import models as billing_models  # noqa: F401
from app.modules.billing.models import CreditAccount, CreditLot
from app.modules.courses import models as course_models  # noqa: F401
from app.modules.fleet.models import Vehicle
from app.modules.identity.models import OperationsAccount as Account
from app.modules.instructors.models import Instructor
from app.modules.licensing import service as licensing
from app.modules.licensing.schemas import Eligibility
from app.modules.notifications import models as notification_models
from app.modules.routes.models import Route
from app.modules.scheduling import special as _special  # noqa: F401
from app.modules.scheduling import policy as _policy  # noqa: F401
from app.modules.scheduling.models import Booking
from app.modules.students.models import Student

SECRET = "test-secret"


@pytest.fixture()
def db(monkeypatch):
    monkeypatch.setattr(licensing, "practical_eligibility", lambda *a, **k: Eligibility(eligible=True))
    monkeypatch.setenv("AUTOMATION_WEBHOOK_SECRET", SECRET)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    session.factory = factory
    yield session
    session.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture()
def world(db):
    staff = Account(name="Staff", role="staff", active=True)
    student = Account(name="Learner", role="student", active=True)
    coach = Account(name="Coach", role="instructor", active=True)
    db.add_all([staff, student, coach])
    db.flush()
    db.add(Student(id=student.id, phone="5550000001"))
    db.add(Instructor(id=coach.id, qualifications="x", categories=["two_wheeler"], weekdays=list(range(7)),
                      opens="00:00", closes="23:59", leave=[], active=True))
    db.add(Vehicle(category="two_wheeler", active=True, plate=f"T-{uuid4().hex[:8]}"))
    route = Route(name="R", categories=["two_wheeler"], pickups=["School"], dropoffs=["Campus"], checkpoints=[],
                  distance_km=1.0, duration_minutes=30, difficulty="beginner", active=True)
    account = CreditAccount(student_id=student.id, category="two_wheeler")
    db.add_all([route, account])
    db.flush()
    lot = CreditLot(account_id=account.id, student_id=student.id, category="two_wheeler",
                    original_credits=2, available_credits=2)
    db.add(lot)
    db.commit()
    now = datetime.now(UTC).replace(microsecond=0)
    service.set_policy(db, staff, student.id, category="two_wheeler", route_id=route.id, pickup="School",
                       dropoff="Campus", deadline_at=now)
    service.set_consent(db, student.id, opted_in=True, call_consent=True)
    db.commit()
    return type("W", (), dict(staff=staff, student=student, route=route, lot=lot, now=now))


def reserve(db, w):
    assert service.tick(db, w.now)["booked"] == 1
    return db.scalar(select(AutoBooking))


def test_reserves_once_with_credit_and_lead(db, world):
    ab = reserve(db, world)
    booking = db.get(Booking, ab.booking_id)
    assert ab.status == "provisional" and ab.needs_followup
    assert ab.expires_at.replace(tzinfo=UTC) == booking.start_at.replace(tzinfo=UTC) - timedelta(hours=3)
    assert booking.start_at.replace(tzinfo=UTC) >= world.now + timedelta(hours=24)
    assert db.get(AutoSetting, world.student.id).state == "booked"
    assert db.get(CreditLot, world.lot.id).reserved_credits == 1
    assert service.tick(db, world.now + timedelta(minutes=1))["booked"] == 0
    assert len(db.scalars(select(AutoBooking)).all()) == 1


def test_exact_three_hour_expiry_returns_credit(db, world):
    ab = reserve(db, world)
    expiry = ab.expires_at.replace(tzinfo=UTC)
    assert service.tick(db, expiry - timedelta(microseconds=1))["expired"] == 0
    assert db.get(AutoBooking, ab.id).status == "provisional"
    assert service.tick(db, expiry)["expired"] == 1
    db.expire_all()
    assert db.get(AutoBooking, ab.id).status == "expired"
    assert db.get(Booking, ab.booking_id).status == "cancelled"
    lot = db.get(CreditLot, world.lot.id)
    assert (lot.available_credits, lot.reserved_credits, lot.used_credits) == (2, 0, 0)
    assert db.get(AutoSetting, world.student.id).state == "expired"
    assert service.tick(db, expiry + timedelta(hours=1))["booked"] == 0  # staff must re-arm


def test_preferences_are_current_and_respected(db, world):
    profile = db.get(Account, world.student.id)
    profile.preferred_windows = [{"weekdays": [0, 1, 2, 3, 4, 5, 6], "start": "10:00", "end": "12:00"}]
    db.commit()
    ab = reserve(db, world)
    local = db.get(Booking, ab.booking_id).start_at.replace(tzinfo=UTC).astimezone(
        __import__("zoneinfo").ZoneInfo("Asia/Kolkata"))
    assert 10 <= local.hour < 12
    # Windows nobody can satisfy: nothing is booked.
    db.get(AutoSetting, world.student.id).state = "armed"
    db.get(AutoBooking, ab.id).status = "cancelled"
    db.get(Booking, ab.booking_id).status = "cancelled"
    profile.preferred_windows = [{"weekdays": [0, 1, 2, 3, 4, 5, 6], "start": "02:00", "end": "03:00"}]
    db.commit()
    assert service.tick(db, world.now)["booked"] == 0


def test_self_booking_wins_and_deadline_lead_closes(db, world):
    from app.modules.scheduling import service as scheduling
    from app.modules.scheduling.schemas import BookingCreate
    slot = scheduling.list_availability(db, category="two_wheeler", kind="practical", student_id=world.student.id,
                                        range_start=world.now + timedelta(hours=30), range_end=world.now + timedelta(days=2),
                                        route_id=world.route.id, pickup="School", dropoff="Campus")[0]
    student = db.get(Account, world.student.id)
    scheduling.create_booking(db, student, BookingCreate(
        instructor_id=slot.instructor_id, vehicle_id=slot.vehicle_id, route_id=world.route.id, category="two_wheeler",
        kind="practical", start_at=slot.start_at, end_at=slot.end_at, pickup="School", dropoff="Campus"))
    db.commit()
    assert service.tick(db, world.now)["booked"] == 0
    assert db.get(AutoSetting, world.student.id).state == "closed"
    db.get(AutoSetting, world.student.id).state = "armed"
    db.get(AutoSetting, world.student.id).deadline_at = world.now + timedelta(hours=5)
    db.commit()
    service.tick(db, world.now)
    assert db.get(AutoSetting, world.student.id).state == "armed"


class Flaky:
    def __init__(self, fail):
        self.fail, self.keys = fail, []

    def place(self, request):
        self.keys.append(request.key)
        if len(self.keys) <= self.fail:
            raise provider.ProviderError("busy")
        return "ref"


def test_call_retries_back_off_then_fall_back_to_human(db, world):
    flaky = Flaky(fail=99)
    provider.set_provider(flaky)
    try:
        ab = reserve(db, world)
        call = db.scalar(select(AutoCall))
        t = world.now
        service.tick(db, t)
        assert call.attempts == 1 and call.next_attempt_at.replace(tzinfo=UTC) == t + timedelta(minutes=15)
        service.tick(db, t + timedelta(minutes=14))
        assert call.attempts == 1
        service.tick(db, t + timedelta(minutes=15))
        service.tick(db, t + timedelta(minutes=45))
        assert call.attempts == 3 and call.status == "pending"
        service.tick(db, t + timedelta(minutes=135))
        assert call.status == "fallback" and flaky.keys == [f"firstgear-auto-call-{call.id}"] * 3
        assert db.get(AutoBooking, ab.id).needs_followup
        from app.modules.notifications.models import Call, Notification
        assert db.scalar(select(Call).filter_by(purpose="confirmation")) is not None
        assert db.scalar(select(Notification).where(Notification.dedupe_key == f"auto-inapp-{ab.id}"))
    finally:
        provider.set_provider(provider.SandboxProvider())


def test_opt_out_stops_calls_and_uses_in_app_only(db, world):
    reserve(db, world)
    service.set_consent(db, world.student.id, opted_in=True, call_consent=False)
    db.commit()
    spy = Flaky(fail=0)
    provider.set_provider(spy)
    try:
        service.tick(db, world.now + timedelta(minutes=1))
    finally:
        provider.set_provider(provider.SandboxProvider())
    from app.modules.notifications.models import Call
    assert spy.keys == [] and db.scalar(select(AutoCall)).status == "fallback"
    assert db.scalar(select(Call)) is None


def client(db, user):
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[operations_user] = lambda: user
    return TestClient(app)


def signed(body: dict, secret=SECRET):
    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return {"content": raw, "headers": {"x-automation-signature": sig, "content-type": "application/json"}}


def test_outcomes_are_authenticated_and_idempotent(db, world):
    ab = reserve(db, world)
    call = db.scalar(select(AutoCall))
    http = client(db, world.staff)
    url = f"/automation/calls/{call.id}/outcome"
    body = {"event_id": "evt-1", "outcome": "confirm"}
    assert http.post(url, **signed(body, "wrong")).status_code == 401
    first = http.post(url, **signed(body))
    assert first.status_code == 200 and first.json()["status"] == "confirmed"
    assert http.post(url, **signed(body)).json() == first.json()
    assert http.post(url, **signed({"event_id": "evt-1", "outcome": "human"})).status_code == 409
    assert db.get(AutoBooking, ab.id).status == "confirmed"
    assert service.tick(db, world.now + timedelta(hours=5))["expired"] == 0


def test_unconfigured_secret_rejects(db, world, monkeypatch):
    reserve(db, world)
    monkeypatch.delenv("AUTOMATION_WEBHOOK_SECRET")
    call = db.scalar(select(AutoCall))
    assert client(db, world.staff).post(f"/automation/calls/{call.id}/outcome",
                                        **signed({"event_id": "e", "outcome": "confirm"})).status_code == 503


def test_human_outcome_and_reschedule_use_scheduling(db, world):
    ab = reserve(db, world)
    call = db.scalar(select(AutoCall))
    http = client(db, world.staff)
    url = f"/automation/calls/{call.id}/outcome"
    human = http.post(url, **signed({"event_id": "h1", "outcome": "human"}))
    assert human.json()["needs_followup"] and db.get(AutoCall, call.id).status == "fallback"
    from app.modules.scheduling.service import list_availability
    old = db.get(Booking, ab.booking_id).start_at
    slots = list_availability(db, category="two_wheeler", kind="practical", student_id=world.student.id,
                              range_start=world.now + timedelta(hours=30), range_end=world.now + timedelta(days=5),
                              route_id=world.route.id, pickup="School", dropoff="Campus", omit_booking_id=ab.booking_id)
    new = next(s for s in slots if s.start_at.replace(tzinfo=None) != old.replace(tzinfo=None))
    res = http.post(f"/automation/bookings/{ab.id}/action", json={
        "action": "reschedule", "start_at": new.start_at.isoformat(), "end_at": new.end_at.isoformat()})
    assert res.status_code == 200 and res.json()["status"] == "confirmed"
    db.expire_all()
    assert db.get(Booking, ab.booking_id).start_at.replace(tzinfo=UTC) == new.start_at


def test_confirm_after_expiry_rejected_and_student_scope(db, world):
    ab = reserve(db, world)
    other = Account(id=999, name="Other", role="student", active=True)
    assert client(db, other).post(f"/automation/bookings/{ab.id}/action", json={"action": "confirm"}).status_code == 404
    with pytest.raises(Exception) as err:
        service.confirm(db, ab, ab.expires_at.replace(tzinfo=UTC))
    assert err.value.status_code == 409
    mine = client(db, db.get(Account, world.student.id))
    assert mine.put("/automation/me", json={"opted_in": False}).json()["opted_in"] is False
    assert client(db, world.staff).put(f"/automation/students/{world.student.id}", json={
        "category": "two_wheeler", "route_id": world.route.id,
        "deadline_at": (world.now + timedelta(days=9)).isoformat()}).json()["state"] == "armed"
    assert mine.put("/automation/students/1", json={}).status_code in (403, 422)


def test_deadline_triggers_booking_even_when_earlier_than_available_slot(db, world):
    setting = db.get(AutoSetting, world.student.id)
    setting.deadline_at = world.now + timedelta(hours=1)
    db.commit()
    assert service.tick(db, world.now + timedelta(minutes=59))["booked"] == 0
    assert service.tick(db, world.now + timedelta(hours=1))["booked"] == 1
    booking = db.get(Booking, db.scalar(select(AutoBooking)).booking_id)
    assert booking.start_at.replace(tzinfo=UTC) > setting.deadline_at.replace(tzinfo=UTC)


def test_no_matching_slot_notifies_staff(db, world, monkeypatch):
    from app.modules.scheduling.schemas import AvailabilitySlot
    from app.modules.notifications.models import Notification
    slot = AvailabilitySlot(start_at=world.now + timedelta(days=2), end_at=world.now + timedelta(days=2, hours=1),
                            category="two_wheeler", kind="practical", instructor_id=1, vehicle_id=1,
                            preferred_time=True, preference_mismatches=["vehicle"])
    monkeypatch.setattr(service.scheduling, "list_availability", lambda *a, **kw: [slot])
    assert service.tick(db, world.now)["booked"] == 0
    assert db.get(AutoSetting, world.student.id).state == "closed"
    assert db.scalar(select(Notification).where(Notification.recipient_user_id == str(world.staff.id),
                                                Notification.title == "Automatic booking needs follow-up"))


def test_no_credit_notifies_staff(db, world):
    from app.modules.notifications.models import Notification
    lot = db.get(CreditLot, world.lot.id)
    lot.available_credits = 0
    db.commit()
    assert service.tick(db, world.now)["booked"] == 0
    assert db.scalar(select(Notification).where(Notification.recipient_user_id == str(world.staff.id),
                                                Notification.title == "Automatic booking needs follow-up"))


def test_tick_with_expiring_session(db, world):
    session = sessionmaker(bind=db.bind)()
    try:
        assert service.tick(session, world.now)["booked"] == 1
        assert service.tick(session, world.now)["calls"] == 1
    finally:
        session.close()


def test_student_cancel_after_expiry_refunds(db, world):
    ab = reserve(db, world)
    service.cancel(db, ab, world.student, ab.expires_at.replace(tzinfo=UTC))
    db.commit()
    lot = db.get(CreditLot, world.lot.id)
    assert (ab.status, lot.available_credits, lot.reserved_credits, lot.used_credits) == ("expired", 2, 0, 0)
    assert db.get(AutoSetting, world.student.id).state == "expired"


def test_placed_call_is_not_dialed_again(db, world):
    spy = Flaky(fail=0)
    provider.set_provider(spy)
    try:
        reserve(db, world)
        service.tick(db, world.now)
        service.tick(db, world.now + timedelta(hours=1))
        assert len(spy.keys) == 1
    finally:
        provider.set_provider(provider.SandboxProvider())



def test_staff_can_delay_an_unsent_call_only_before_expiry(db, world):
    from app.modules.automation.router import CallSchedule, schedule_call
    from fastapi import HTTPException
    ab = reserve(db, world)
    payload = CallSchedule(scheduled_at=world.now + timedelta(minutes=30))
    with pytest.raises(HTTPException, match="Only staff"):
        schedule_call(ab.id, payload, db, world.student)
    with pytest.raises(HTTPException, match="future time"):
        schedule_call(ab.id, CallSchedule(scheduled_at=service._utc(ab.expires_at)), db, world.staff)
    result = schedule_call(ab.id, payload, db, world.staff)
    assert schedule_call(ab.id, payload, db, world.staff) == result
    assert service.tick(db, world.now + timedelta(minutes=29))["calls"] == 0
    assert len(db.scalars(select(AutoCall)).all()) == 1
