"""Temporary walk-in passwords, exercised on a private in-memory SQLite database."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.modules.audit.models import AuditEvent
from app.modules.identity import invitations
from app.modules.identity.models import (
    Account,
    AccountInvitation,
    LoginSession,
    OperationsAccount,
    Role,
)
from app.modules.identity.schemas import Signup
from app.modules.identity.service import create_account
from app.modules.students.models import Student

PREFIX = "/api/v1/auth"
NEW = "a brand new passphrase!"
TABLES = [Base.metadata.tables[n] for n in (
    "operations_accounts", "accounts", "login_sessions", "students",
    "audit_events", "account_invitations", "auth_budgets", "scheduling_settings", "password_resets")]


@pytest.fixture
def env():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine, tables=TABLES)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    def override():
        with Session() as db:
            yield db

    app.dependency_overrides[get_db] = override
    with Session() as db:
        for email, role in (("m@example.com", Role.MANAGER), ("i@example.com", Role.INSTRUCTOR)):
            create_account(db, Signup(email=email, display_name=role, password="p" * 16), role)
        profile = OperationsAccount(name="Walk In", email=None, role="student")
        db.add(profile)
        db.flush()
        db.add(Student(id=profile.id, phone="9999999999"))
        db.commit()
        student_id = profile.id
    yield Session, student_id
    app.dependency_overrides.clear()


def login(client, email, password):
    return client.post(f"{PREFIX}/login", json={"email": email, "password": password})


def issue(Session, student_id, **body):
    with TestClient(app) as manager:
        assert login(manager, "m@example.com", "p" * 16).status_code == 200
        return manager.post(f"{PREFIX}/students/{student_id}/temporary-password",
                            json={"email": "walk@example.com", **body})


def test_flow_gate_change_and_revocation(env, caplog):
    Session, sid = env
    caplog.set_level("DEBUG")
    response = issue(Session, sid)
    assert response.status_code == 201
    temp = response.json()["password"]
    assert "no-store" in response.headers["cache-control"]
    with Session() as db:
        account = db.scalar(select(Account).where(Account.email == "walk@example.com"))
        assert temp not in account.password_hash and account.must_change_password
        assert db.get(Student, sid).account_id == account.id
        assert temp not in " ".join(f"{e.action}{e.target_id}" for e in db.scalars(select(AuditEvent)))
    assert temp not in caplog.text

    with TestClient(app) as learner, TestClient(app) as second:
        assert login(learner, "walk@example.com", temp).status_code == 200
        assert login(second, "walk@example.com", temp).status_code == 200
        assert learner.get(f"{PREFIX}/me").json()["must_change_password"] is True
        # Normal access is blocked, except the password change itself.
        assert learner.get(f"{PREFIX}/me/booking-preferences").status_code == 403
        assert learner.get(f"{PREFIX}/directory").status_code == 403
        assert learner.put(f"{PREFIX}/password", json={"current_password": temp, "new_password": temp}).status_code == 400
        assert learner.put(f"{PREFIX}/password", json={"current_password": temp, "new_password": "short"}).status_code == 422
        assert learner.put(f"{PREFIX}/password", json={"current_password": temp, "new_password": NEW}).status_code == 204
        # Every temporary session is revoked; the old password is dead.
        assert second.get(f"{PREFIX}/me").status_code == 401
        assert login(second, "walk@example.com", temp).status_code == 401
        assert login(second, "walk@example.com", NEW).status_code == 200
        assert second.get(f"{PREFIX}/me").json()["must_change_password"] is False
        assert second.get(f"{PREFIX}/me/booking-preferences").status_code != 403


def test_expiry_blocks_login_and_existing_sessions(env):
    Session, sid = env
    temp = issue(Session, sid).json()["password"]
    with TestClient(app) as learner:
        assert login(learner, "walk@example.com", temp).status_code == 200
        with Session() as db:
            db.execute(Account.__table__.update().values(
                temporary_expires_at=datetime.now(UTC) - timedelta(seconds=1)))
            db.commit()
        assert learner.get(f"{PREFIX}/me").status_code == 401
        assert learner.put(f"{PREFIX}/password", json={"current_password": temp, "new_password": NEW}).status_code == 401
        assert login(learner, "walk@example.com", temp).status_code == 401


def test_session_lifetime_capped_at_temporary_expiry(env):
    Session, sid = env
    temp = issue(Session, sid).json()["password"]
    with TestClient(app) as learner:
        login(learner, "walk@example.com", temp)
    with Session() as db:
        limit, account_id = db.execute(select(Account.temporary_expires_at, Account.id)
                                       .where(Account.email == "walk@example.com")).one()
        expires = db.scalar(select(LoginSession.expires_at).where(LoginSession.account_id == account_id))
        assert expires.replace(tzinfo=UTC) <= limit.replace(tzinfo=UTC)


def test_permissions_and_bindings(env):
    Session, sid = env
    with TestClient(app) as instructor:
        login(instructor, "i@example.com", "p" * 16)
        assert instructor.post(f"{PREFIX}/students/{sid}/temporary-password", json={"email": "a@example.com"}).status_code == 403
    with TestClient(app) as anonymous:
        assert anonymous.post(f"{PREFIX}/students/{sid}/temporary-password", json={}).status_code == 401
    assert issue(Session, 9999).status_code == 404
    assert issue(Session, sid).status_code == 201
    assert issue(Session, sid).status_code == 409  # profile already has a login


def test_email_required_and_unique(env):
    Session, sid = env
    with TestClient(app) as manager:
        login(manager, "m@example.com", "p" * 16)
        assert manager.post(f"{PREFIX}/students/{sid}/temporary-password", json={}).status_code == 422
        assert manager.post(f"{PREFIX}/students/{sid}/temporary-password", json={"email": "M@example.com"}).status_code == 409


def test_invitations_still_work_and_are_retired_by_temporary_password(env):
    Session, sid = env
    with Session() as db:
        manager = db.scalar(select(Account).where(Account.email == "m@example.com"))
        profile = db.get(OperationsAccount, sid)
        _, token = invitations.issue(db, profile, "student", manager.id, email="invited@example.com")
        db.commit()
    with TestClient(app) as client:
        assert client.get(f"{PREFIX}/invitations/{token}").status_code == 200
    assert issue(Session, sid, email="invited@example.com").status_code == 201
    with TestClient(app) as client:
        assert client.get(f"{PREFIX}/invitations/{token}").status_code == 404

    # Without a temporary password, activation is unchanged and yields a normal account.
    with Session() as db:
        profile = OperationsAccount(name="Other", email=None, role="student")
        db.add(profile); db.flush()
        db.add(Student(id=profile.id, phone="8888888888")); db.commit()
        manager = db.scalar(select(Account).where(Account.email == "m@example.com"))
        _, token = invitations.issue(db, profile, "student", manager.id, email="o@example.com")
        db.commit()
    with TestClient(app) as client:
        r = client.post(f"{PREFIX}/invitations/{token}/activate", json={"email": "o@example.com", "password": NEW})
        assert r.status_code == 201 and r.json()["must_change_password"] is False
        assert login(client, "o@example.com", NEW).status_code == 200
        assert client.get(f"{PREFIX}/me/booking-preferences").status_code != 403
