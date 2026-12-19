"""Verify HTTP privacy, shared failure budgets and guardian privilege separation."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core import http_policy
from app.core.security import SESSION_COOKIE, new_session_token, session_digest
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.modules.identity.models import Account, LoginSession, OperationsAccount, Role

ROOT = "/api/v1"


@pytest.fixture
def sessions(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)

    def dependency():
        with factory() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, dependency)
    yield factory
    engine.dispose()


def test_parent_cannot_access_operations_but_can_list_linked_children(sessions):
    token = new_session_token()
    with sessions.begin() as db:
        account = Account(id=uuid4(), email="parent@example.com", display_name="Guardian",
                          operations_id=1, role=Role.PARENT, password_hash="unused")
        db.add_all([OperationsAccount(id=1, name="Guardian", role="parent"), account,
                    LoginSession(token_digest=session_digest(token), account_id=account.id,
                                 expires_at=datetime.now(UTC) + timedelta(minutes=30))])
    with TestClient(app) as client:
        client.cookies.set(SESSION_COOKIE, token)
        assert client.get(f"{ROOT}/auth/me").json()["role"] == "parent"
        assert client.get(f"{ROOT}/students/parent/children").json() == []
        assert client.get(f"{ROOT}/students/parent/children/42").status_code == 404
        for path in ("billing/invoices", "scheduling/bookings", "courses/enrolments",
                     "fleet/vehicles", "enquiries", "dashboard"):
            result = client.get(f"{ROOT}/{path}")
            assert result.status_code == 403, (path, result.text)
            assert result.headers["Cache-Control"] == "private, no-store"
        with sessions.begin() as db:
            db.get(Account, account.id).role = Role.STUDENT
            db.get(OperationsAccount, 1).role = "manager"
        assert client.get(f"{ROOT}/billing/invoices").status_code == 403


@pytest.mark.parametrize(("action", "path"), [
    ("login", "login"), ("signup", "signup"), ("activate_invitation", "invitations/placeholder/activate")
])
def test_auth_window_shared_between_clients_and_independent_by_ip(sessions, monkeypatch, action, path):
    monkeypatch.setitem(http_policy.AUTH_BUDGETS, action, 2)
    monkeypatch.setattr(http_policy, "time", lambda: 121)
    url = f"{ROOT}/auth/{path}"
    with TestClient(app, client=("192.0.2.18", 6543)) as a, TestClient(app, client=("192.0.2.18", 7143)) as b:
        for client in (a, b):
            assert client.post(url, json={}).status_code == 422
        response = b.post(url.replace("placeholder", "second-token"), json={},
                          headers={"X-Forwarded-For": "192.0.2.33"})
        assert response.status_code == 429
        assert response.headers["Retry-After"] == "59"
        assert response.headers["Cache-Control"] == "private, no-store"
        with TestClient(app, client=("192.0.2.33", 8080)) as other:
            assert other.post(url, json={}).status_code == 422
        monkeypatch.setattr(http_policy, "time", lambda: 180)
        assert a.post(url, json={}).status_code == 422
    with sessions() as db:
        buckets = db.scalars(select(http_policy.AuthBudget)).all()
        assert len(buckets) == 2
        assert all("192.0.2" not in row.bucket for row in buckets)


def test_logs_use_route_templates_and_never_include_invitation_or_query(sessions, caplog):
    token = new_session_token()
    with TestClient(app) as client:
        response = client.get(f"{ROOT}/auth/invitations/{token}?email=test@example.com")
        assert response.status_code == 404
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert response.headers["Cache-Control"] == "private, no-store"
        client.get(f"{ROOT}/missing/{token}")
    logs = [record.getMessage() for record in caplog.records if record.name == "firstgear.http"]
    assert len(logs) == 2
    assert all(token not in line and "test@example.com" not in line for line in logs)
    first = json.loads(logs[0])
    assert first["route"].endswith("/auth/invitations/{token}")
    assert first["status"] == 404 and first["request_id"] == response.headers["X-Request-ID"]
    assert json.loads(logs[1])["route"] == "unmatched"


def test_demo_connection_can_reserve_budget_without_committing_fixture(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/preview.sqlite")
    http_policy.AuthBudget.__table__.create(engine)
    try:
        with engine.begin() as outer:
            def dependency():
                with sessionmaker(bind=outer, join_transaction_mode="create_savepoint")() as db:
                    yield db

            monkeypatch.setitem(app.dependency_overrides, get_db, dependency)
            with TestClient(app) as client:
                assert client.post(f"{ROOT}/auth/login", json={}).status_code == 422
            assert outer.in_transaction()
            outer.rollback()
        with engine.connect() as conn:
            assert conn.scalar(select(http_policy.AuthBudget.requests)) == 1
    finally:
        engine.dispose()
