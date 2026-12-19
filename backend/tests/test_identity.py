"""Exercise the auth API against a disposable migrated PostgreSQL database."""

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, or_

from app.core.security import SESSION_COOKIE, session_digest
from app.db.session import SessionLocal
from app.main import app
from app.modules.audit.models import AuditEvent
from app.modules.identity.models import Account, LoginSession, Role
from app.modules.identity.schemas import Signup
from app.modules.identity.service import create_account

pytestmark = pytest.mark.skipif(
    os.environ.get("FIRSTGEAR_TEST_POSTGRES") != "1",
    reason="Set FIRSTGEAR_TEST_POSTGRES=1 with DATABASE_URL pointing at a migrated test database.",
)
PREFIX = "/api/v1/auth"
PASSWORD = "original test passphrase"


@pytest.fixture
def sample_accounts():
    suffix = uuid4().hex
    accounts = {
        role: {"email": f"{role}-{suffix}@example.com", "display_name": role, "password": PASSWORD}
        for role in ("student", "admin", "staff")
    }
    with SessionLocal() as db:
        create_account(db, Signup(**accounts["admin"]), Role.ADMINISTRATOR)

    yield accounts

    with SessionLocal() as db:
        account_ids = db.scalars(select(Account.id).where(
            Account.email.in_([data["email"] for data in accounts.values()])
        )).all()
        db.execute(delete(AuditEvent).where(or_(
            AuditEvent.actor_id.in_(account_ids),
            (AuditEvent.target_type == "account") & AuditEvent.target_id.in_([str(value) for value in account_ids]),
        )))
        db.execute(delete(Account).where(Account.id.in_(account_ids)))
        db.commit()


def login(client, record, password=PASSWORD):
    return client.post(f"{PREFIX}/login", json={"email": record["email"], "password": password})


def test_signup_password_expiry_and_logout(sample_accounts):
    student = sample_accounts["student"]
    with TestClient(app) as client, TestClient(app) as second_client:
        assert client.get(f"{PREFIX}/me").status_code == 401
        assert client.post(f"{PREFIX}/signup", json={**student, "role": "administrator"}).status_code == 422
        assert client.post(f"{PREFIX}/signup", json={**student, "password": "short"}).status_code == 422
        response = client.post(f"{PREFIX}/signup", json=student)
        assert response.status_code == 201
        assert response.json()["role"] == "student"
        assert "password_hash" not in response.json()
        assert client.post(f"{PREFIX}/signup", json={**student, "email": student["email"].upper()}).status_code == 409
        assert login(client, {"email": "missing@example.com"}).status_code == 401
        assert login(client, student, "wrong").status_code == 401
        response = login(client, student)
        assert response.status_code == 200
        assert "HttpOnly" in response.headers["set-cookie"]
        assert "SameSite=strict" in response.headers["set-cookie"]
        assert client.get(f"{PREFIX}/me").json()["email"] == student["email"]
        assert client.get(f"{PREFIX}/accounts").status_code == 403
        assert client.post(f"{PREFIX}/logout", headers={"Origin": "https://other.example"}).status_code == 403

        with SessionLocal() as db:
            stored = db.get(LoginSession, session_digest(client.cookies[SESSION_COOKIE]))
            assert stored
            stored.expires_at = datetime.now(UTC)
            db.commit()
        assert client.get(f"{PREFIX}/me").status_code == 401

        assert login(client, student).status_code == 200
        assert login(second_client, student).status_code == 200
        new_password = "updated test passphrase"
        assert client.put(f"{PREFIX}/password", json={
            "current_password": PASSWORD, "new_password": new_password,
        }).status_code == 204
        assert client.get(f"{PREFIX}/me").status_code == 401
        assert second_client.get(f"{PREFIX}/me").status_code == 401
        assert login(client, student).status_code == 401
        assert login(client, student, new_password).status_code == 200
        token = client.cookies[SESSION_COOKIE]
        assert client.post(f"{PREFIX}/logout").status_code == 204
        with SessionLocal() as db:
            assert db.get(LoginSession, session_digest(token)) is None


def test_administrator_manages_staff_and_revokes_access(sample_accounts):
    with TestClient(app) as admin, TestClient(app) as staff:
        response = login(admin, sample_accounts["admin"])
        assert response.status_code == 200
        admin_id = response.json()["id"]
        response = admin.post(f"{PREFIX}/accounts", json={**sample_accounts["staff"], "role": "instructor"})
        assert response.status_code == 201
        staff_id = response.json()["id"]
        assert login(staff, sample_accounts["staff"]).json()["role"] == "instructor"
        assert staff.put(f"{PREFIX}/accounts/{staff_id}", json={"role": "administrator", "active": True}).status_code == 403
        assert admin.get(f"{PREFIX}/accounts").status_code == 200
        assert admin.put(f"{PREFIX}/accounts/{admin_id}", json={"role": "student", "active": True}).status_code == 409
        assert admin.put(f"{PREFIX}/accounts/{staff_id}", json={"role": "manager", "active": False}).status_code == 200
        assert staff.get(f"{PREFIX}/me").status_code == 401
        assert login(staff, sample_accounts["staff"]).status_code == 401
        assert admin.put(f"{PREFIX}/accounts/{staff_id}", json={"role": "manager", "active": True}).status_code == 200
        assert login(staff, sample_accounts["staff"]).json()["role"] == "manager"


def test_env_bootstrap_resets_only_named_administrator(sample_accounts, monkeypatch):
    import sys
    from app.core.security import password_hash
    from app.modules.identity import bootstrap

    admin = sample_accounts["admin"]
    new_password = "recovered hosted passphrase"
    monkeypatch.setattr(sys, "argv", ["bootstrap", "--from-env"])
    monkeypatch.setenv("FIRSTGEAR_ADMIN_EMAIL", admin["email"])
    monkeypatch.setenv("FIRSTGEAR_ADMIN_PASSWORD", new_password)

    def stored_hash():
        with SessionLocal() as db:
            return db.scalar(select(Account.password_hash).where(Account.email == admin["email"]))

    monkeypatch.delenv("FIRSTGEAR_ADMIN_RESET", raising=False)
    bootstrap.main()  # an administrator exists, so plain bootstrap is a no-op
    assert password_hash.verify(PASSWORD, stored_hash())

    with TestClient(app) as client:
        assert login(client, admin).status_code == 200
        monkeypatch.setenv("FIRSTGEAR_ADMIN_RESET", "1")
        bootstrap.main()
        assert client.get(f"{PREFIX}/me").status_code == 401  # old session revoked
        assert login(client, admin).status_code == 401
        assert login(client, admin, new_password).status_code == 200

    student = sample_accounts["student"]
    with SessionLocal() as db:
        create_account(db, Signup(**student), Role.STUDENT)
    monkeypatch.setenv("FIRSTGEAR_ADMIN_EMAIL", student["email"])
    with pytest.raises(SystemExit):
        bootstrap.main()
    with SessionLocal() as db:
        assert db.scalar(select(Account.role).where(Account.email == student["email"])) == Role.STUDENT
