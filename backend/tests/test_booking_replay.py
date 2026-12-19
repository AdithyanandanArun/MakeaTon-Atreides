"""Booking replay remains scoped to the actor and commits with the booking."""
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.dependencies import operations_user
from app.db.base import Base
from app.db.session import get_db
from app.modules.identity.models import OperationsAccount
from app.modules.scheduling.api import router
from app.modules.scheduling import service
from app.modules.scheduling.models import Booking, BookingReplay


def test_booking_replays_are_atomic_and_actor_scoped(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine, tables=[OperationsAccount.__table__, Booking.__table__, BookingReplay.__table__])
    with Session(engine, expire_on_commit=False) as db:
        db.add_all([OperationsAccount(id=i, name=f"User {i}", email=f"u{i}@test.invalid", role="student", active=True) for i in (1, 2)])
        db.commit()
        actor = {"id": 1}
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[operations_user] = lambda: db.get(OperationsAccount, actor["id"])
        def create(db, user, request):
            booking = Booking(student_id=user.id, vehicle_id=1, category=request.category, kind=request.kind,
                              start_at=request.start_at, end_at=request.end_at, status="confirmed")
            db.add(booking)
            db.flush()
            return booking
        def join(db, user, session_id, request):
            return create(db, user, SimpleNamespace(category="two_wheeler", kind="practical", start_at=datetime(2027, 1, 1, tzinfo=timezone.utc), end_at=datetime(2027, 1, 1, 1, tzinfo=timezone.utc)))
        def views(db, bookings):
            return [{column.name: getattr(booking, column.name) for column in Booking.__table__.columns} for booking in bookings]
        monkeypatch.setattr(service, "create_booking", create)
        monkeypatch.setattr(service, "join_session", join)
        monkeypatch.setattr(service, "booking_views", views)
        client = TestClient(app)
        body = {"category": "two_wheeler", "kind": "practical", "start_at": "2027-01-01T00:00:00Z", "end_at": "2027-01-01T01:00:00Z"}
        headers = {"Idempotency-Key": "same-key"}
        first = client.post("/scheduling/bookings", json=body, headers=headers)
        assert first.status_code == 201
        assert client.post("/scheduling/bookings", json=body, headers=headers).json() == first.json()
        assert client.post("/scheduling/bookings", json={**body, "note": "changed"}, headers=headers).status_code == 409
        assert client.post("/scheduling/sessions/10/join", json={"pickup": "A", "dropoff": "B"}, headers=headers).status_code == 409
        actor["id"] = 2
        second = client.post("/scheduling/bookings", json=body, headers=headers)
        assert second.status_code == 201 and second.json()["id"] != first.json()["id"]
        join_headers = {"Idempotency-Key": "join-key"}
        joined = client.post("/scheduling/sessions/10/join", json={"pickup": "A", "dropoff": "B"}, headers=join_headers)
        assert joined.status_code == 201
        assert client.post("/scheduling/sessions/10/join", json={"pickup": "A", "dropoff": "B"}, headers=join_headers).json() == joined.json()
        assert client.post("/scheduling/sessions/11/join", json={"pickup": "A", "dropoff": "B"}, headers=join_headers).status_code == 409
        assert db.scalar(select(func.count()).select_from(Booking)) == 3
        assert db.scalar(select(func.count()).select_from(BookingReplay)) == 3
    engine.dispose()


def test_claim_rolls_back_with_failed_booking():
    from app.modules.scheduling import replay
    from app.modules.scheduling.schemas import SessionJoin

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[OperationsAccount.__table__, BookingReplay.__table__])
    with Session(engine) as db:
        db.add(OperationsAccount(id=1, name="User", email="user@test.invalid", role="student", active=True))
        db.commit()
        request = SessionJoin(pickup="A", dropoff="B")
        replay.claim(db, 1, "retry", "join:10", request)
        db.rollback()
        row, saved = replay.claim(db, 1, "retry", "join:10", request)
        assert row is not None and saved is None
        db.rollback()
    engine.dispose()


def test_postgres_concurrent_same_key_booking_replay(monkeypatch):
    """A competing transaction waits for and replays the first committed booking."""
    import os
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    from threading import Event
    from uuid import uuid4

    import pytest
    from sqlalchemy.orm import sessionmaker
    from app.modules.fleet.models import Vehicle
    from app.modules.scheduling import api, replay
    from app.modules.scheduling.schemas import BookingCreate

    url = os.getenv("TEST_DATABASE_URL")
    if not url or not url.startswith("postgresql"):
        pytest.skip("Requires a migrated disposable PostgreSQL TEST_DATABASE_URL")
    engine = create_engine(url)
    sessions = sessionmaker(engine, expire_on_commit=False, autoflush=False)
    token = uuid4().hex
    with sessions.begin() as db:
        user = OperationsAccount(name="Replay User", email=f"{token}@test.invalid", role="student", active=True)
        vehicle = Vehicle(plate=token[:12], category="two_wheeler")
        other_user = OperationsAccount(name="Other User", email=f"other-{token}@test.invalid", role="student", active=True)
        other_vehicle = Vehicle(plate=("o" + token[:11]), category="two_wheeler")
        db.add_all([user, vehicle, other_user, other_vehicle])
        db.flush()
        user_id, vehicle_id, other_id, other_vehicle_id = user.id, vehicle.id, other_user.id, other_vehicle.id

    started, competitor, release = Event(), Event(), Event()
    original_claim = replay.claim
    def claim(db, actor_id, key, action, request):
        if started.is_set():
            competitor.set()
        return original_claim(db, actor_id, key, action, request)
    def create(db, actor, request):
        booking = Booking(student_id=None, vehicle_id=vehicle_id if actor.id == user_id else other_vehicle_id, category=request.category,
                          kind=request.kind, start_at=request.start_at, end_at=request.end_at,
                          status="confirmed")
        db.add(booking)
        db.flush()
        if actor.id == user_id:
            started.set()
            assert release.wait(10)
        return booking
    def views(db, bookings):
        return [{column.name: getattr(booking, column.name) for column in Booking.__table__.columns} for booking in bookings]
    monkeypatch.setattr(replay, "claim", claim)
    monkeypatch.setattr(service, "create_booking", create)
    monkeypatch.setattr(service, "booking_views", views)
    request = BookingCreate(category="two_wheeler", kind="practical", start_at="2035-01-01T00:00:00Z", end_at="2035-01-01T01:00:00Z")
    key = f"race-{token}"
    def book(actor_id=user_id):
        with sessions() as db:
            result = api.create_booking(request, db, db.get(OperationsAccount, actor_id), key)
            return api.BookingRead.model_validate(result).model_dump(mode="json")
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            first = pool.submit(book)
            if not started.wait(3):
                first.result(timeout=1)
                pytest.fail("First booking did not reach the creation step")
            second = pool.submit(book)
            assert competitor.wait(10)
            other = pool.submit(book, other_id).result(timeout=10)
            try:
                with pytest.raises(TimeoutError):
                    second.result(timeout=0.3)
            finally:
                release.set()
            first_result = first.result(timeout=10)
            assert first_result == second.result(timeout=10)
            assert first_result["id"] != other["id"]
        with sessions() as db:
            assert db.scalar(select(func.count()).select_from(Booking).where(Booking.vehicle_id == vehicle_id)) == 1
            assert db.scalar(select(func.count()).select_from(BookingReplay).where(BookingReplay.actor_id == user_id, BookingReplay.request_key == key)) == 1
            assert db.scalar(select(func.count()).select_from(BookingReplay).where(BookingReplay.actor_id == other_id, BookingReplay.request_key == key)) == 1
    finally:
        release.set()
        engine.dispose()
