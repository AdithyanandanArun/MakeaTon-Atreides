from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from test_notifications import db_session_factory  # noqa: F401
from test_automation import db, world, reserve, Flaky  # noqa: F401
from app.api.learning import AuthenticatedUser, UserRole, get_current_user
from app.db.session import get_db
from app.modules.notifications import worker
from app.modules.notifications.jobs import Job, router


def test_unique_key_and_lease_fencing(db_session_factory, monkeypatch):
    monkeypatch.setattr(worker, "SessionLocal", db_session_factory)
    now = datetime.now(UTC)
    with db_session_factory.begin() as db:
        first = worker.enqueue(db, "events", "one", now)
        job_id = first.id
        assert worker.enqueue(db, "events", "one", now).id == job_id
        with pytest.raises(ValueError):
            worker.enqueue(db, "calls", "one", now)
    with db_session_factory.begin() as db:
        old = worker.claim(db, now)
    with db_session_factory.begin() as db:
        assert worker.claim(db, now) is None
    with db_session_factory.begin() as db:
        new = worker.claim(db, now + worker.LEASE + timedelta(seconds=1))
    assert old[0] == new[0] and old[1] != new[1]
    hits = []
    monkeypatch.setattr(worker, "process_events", lambda db: hits.append(1))
    worker.execute_claim(*old)
    assert not hits
    worker.execute_claim(*new)
    with db_session_factory() as db:
        job = db.get(Job, job_id)
        assert job.status == "succeeded" and job.attempts == 2
    assert hits == [1]


def test_failure_rolls_back_and_retries(db_session_factory, monkeypatch):
    monkeypatch.setattr(worker, "SessionLocal", db_session_factory)
    now = datetime.now(UTC)
    with db_session_factory.begin() as db:
        job = worker.enqueue(db, "events", "failure", now)
        job.max_attempts = 2
        job_id = job.id
    with db_session_factory.begin() as db:
        claim = worker.claim(db, now)
    def fail(db):
        db.add(Job(kind="calls", unique_key="rolled-back", available_at=now))
        db.flush()
        raise ValueError("secret must not be exposed")
    monkeypatch.setattr(worker, "process_events", fail)
    with pytest.raises(ValueError):
        worker.execute_claim(*claim)
    with db_session_factory.begin() as db:
        job = db.get(Job, job_id)
        assert job.status == "pending" and job.last_error == "ValueError"
        assert db.scalar(select(Job).where(Job.unique_key == "rolled-back")) is None
        assert worker.claim(db, now) is None
        claim = worker.claim(db, now + timedelta(minutes=1))
    with pytest.raises(ValueError):
        worker.execute_claim(*claim)
    with db_session_factory() as db:
        assert db.get(Job, job_id).status == "failed"


def test_manager_api(db_session_factory):
    app = FastAPI()
    app.include_router(router)
    role = [UserRole.MANAGER]
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(user_id="1", role=role[0])
    def db_override():
        with db_session_factory() as db:
            yield db
    app.dependency_overrides[get_db] = db_override
    with db_session_factory.begin() as db:
        job = worker.enqueue(db, "events", "manager")
        job.status, job.attempts, job.last_error = "failed", 5, "ValueError"
        job_id = job.id
    with TestClient(app) as client:
        assert client.get("/jobs").json()[0]["id"] == job_id
        assert client.get(f"/jobs/{job_id}").status_code == 200
        assert client.post(f"/jobs/{job_id}/retry").json()["attempts"] == 0
        assert client.post(f"/jobs/{job_id}/retry").status_code == 409
        assert client.get("/jobs/missing").status_code == 404
        role[0] = UserRole.INSTRUCTOR
        assert client.get("/jobs").status_code == 403
        assert client.post(f"/jobs/{job_id}/retry").status_code == 403


def test_reconciliation_contract(monkeypatch):
    class Gateway:
        @staticmethod
        def reconcile_due(db):
            assert db == "session"
            return {"errors": 0}
    monkeypatch.setattr(worker.importlib, "import_module", lambda name: Gateway)
    worker.reconcile("session", datetime.now(UTC))


def test_exhausted_lease_does_not_stop_worker(db_session_factory, monkeypatch):
    monkeypatch.setattr(worker, "SessionLocal", db_session_factory)
    now = datetime.now(UTC)
    with db_session_factory.begin() as db:
        stale = worker.enqueue(db, "events", "stale", now - timedelta(minutes=10))
        stale.status, stale.attempts, stale.max_attempts = "running", 2, 2
        stale.lease_until, stale.lease_token = now - timedelta(minutes=1), "old"
        stale_id = stale.id
        pending_id = worker.enqueue(db, "events", "next", now - timedelta(minutes=5)).id
    seen = []
    monkeypatch.setattr(worker, "execute_claim", lambda job_id, token: seen.append(job_id))
    worker.run(once=True)
    with db_session_factory() as db:
        stale = db.get(Job, stale_id)
        assert stale.status == "failed" and stale.lease_token is None and stale.lease_until is None
    assert pending_id in seen


def test_automation_batch_uses_service(monkeypatch):
    from app.modules.automation import service
    now = datetime.now(UTC)
    calls = []
    monkeypatch.setattr(service, "tick", lambda db, when: calls.append((db, when)))
    worker.automation_batch("session", now)
    assert calls == [("session", now)]


def test_automation_batch_places_once_with_consent(db, world):
    from app.modules.automation import provider
    from app.modules.automation.models import AutoCall

    reserve(db, world)
    spy = Flaky(fail=0)
    provider.set_provider(spy)
    try:
        worker.automation_batch(db, world.now)
        worker.automation_batch(db, world.now + timedelta(hours=1))
        assert len(spy.keys) == 1
        assert db.scalar(select(AutoCall)).status == "placed"
    finally:
        provider.set_provider(None)


def test_automation_batch_does_not_call_without_consent(db, world):
    from app.modules.automation import provider, service

    reserve(db, world)
    service.set_consent(db, world.student.id, opted_in=True, call_consent=False)
    db.commit()
    spy = Flaky(fail=0)
    provider.set_provider(spy)
    try:
        worker.automation_batch(db, world.now)
        assert spy.keys == []
    finally:
        provider.set_provider(None)
