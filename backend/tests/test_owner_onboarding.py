"""Exercise the first Owner and employee credential lifecycle through the API."""
from contextlib import ExitStack
from decimal import Decimal
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import HttpUrl, SecretStr
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401 - register application metadata
from app.core.config import get_settings
from app.db.base import Base
from app.db.session import get_db
from app.modules.billing.models import InstructorRate
from app.modules.identity.models import Account, PasswordReset, Role
from app.modules.identity.router import router
from app.modules.instructors.models import Instructor
from app.modules.reports.models import StaffRate

SETUP_CODE = "private setup code for tests"
PASSWORD = "new personal test password"


@pytest.fixture
def onboarding(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine)
    app = FastAPI()
    app.include_router(router)
    settings = get_settings().model_copy(update={
        "firstgear_owner_setup_code": SecretStr(SETUP_CODE), "session_cookie_secure": False,
    })
    monkeypatch.setattr("app.modules.identity.router.get_settings", lambda: settings)
    monkeypatch.setattr("app.modules.identity.service.get_settings", lambda: settings)

    def db():
        with sessions() as session:
            yield session

    app.dependency_overrides[get_db] = db
    try:
        with ExitStack() as stack:
            clients = [stack.enter_context(TestClient(app)) for _ in range(3)]
            yield sessions, settings, *clients
    finally:
        engine.dispose()


def test_owner_setup_enforces_order_and_closes_after_creation(onboarding):
    _, settings, owner, learner, _ = onboarding
    owner_data = {"email": "owner@example.com", "display_name": "Owner", "password": PASSWORD}
    student = {**owner_data, "email": "student@example.com"}
    assert learner.post("/auth/signup", json=student).status_code == 409
    settings.firstgear_owner_setup_code = None
    assert owner.get("/auth/owner-setup").json() == {"owner_exists": False, "setup_enabled": False}
    assert owner.post("/auth/owner-setup", json={**owner_data, "setup_code": SETUP_CODE}).status_code == 403
    settings.firstgear_owner_setup_code = SecretStr(SETUP_CODE)
    assert owner.get("/auth/owner-setup").json() == {"owner_exists": False, "setup_enabled": True}
    assert owner.post("/auth/owner-setup", json={**owner_data, "setup_code": "wrong"}).status_code == 403
    res = owner.post("/auth/owner-setup", json={**owner_data, "setup_code": SETUP_CODE})
    assert res.status_code == 201
    assert res.json()["role"] == Role.ADMINISTRATOR
    assert SETUP_CODE not in res.text and PASSWORD not in res.text
    assert owner.get("/auth/owner-setup").json() == {"owner_exists": True, "setup_enabled": False}
    assert owner.post("/auth/owner-setup", json={**student, "setup_code": SETUP_CODE}).status_code == 409
    res = learner.post("/auth/signup", json=student)
    assert res.status_code == 201 and res.json()["role"] == Role.STUDENT


@pytest.mark.parametrize("role", [Role.MANAGER, Role.TECHNICAL_STAFF, Role.INSTRUCTOR])
def test_employee_has_pay_and_must_change_password(onboarding, role):
    sessions, _, owner, employee, reset_session = onboarding
    login = {"email": "owner@example.com", "password": PASSWORD}
    assert owner.post("/auth/owner-setup", json={**login, "display_name": "Owner", "setup_code": SETUP_CODE}).status_code == 201
    assert owner.post("/auth/login", json=login).status_code == 200
    info = {
        "email": "employee@example.com", "display_name": "New employee", "phone": "+919555501234",
        "role": role, "hourly_rate": "375.50",
    }
    if role == Role.INSTRUCTOR:
        profile = {"qualifications": "Car instructor", "categories": ["four_wheeler"],
                   "weekdays": [0, 2], "opens": "08:00", "closes": "18:00"}
        assert owner.post("/auth/employees", json=info).status_code == 422
        assert owner.post("/auth/employees", json={**info, "instructor": {**profile, "closes": "07:00"}}).status_code == 422
        info["instructor"] = profile
    response = owner.post("/auth/employees", json=info)
    assert response.status_code == 201, response.text
    credential = response.json()
    temporary = credential["password"]
    assert response.headers["cache-control"] == "no-store"
    assert owner.post("/auth/employees", json=info).status_code == 409
    with sessions() as db:
        account = db.get(Account, UUID(credential["account_id"]))
        assert account.employee_phone == info["phone"]
        assert account.must_change_password and account.temporary_expires_at
        assert temporary != account.password_hash
        if role == Role.INSTRUCTOR:
            assert db.get(Instructor, account.operations_id).weekdays == [0, 2]
            rate = db.scalar(select(InstructorRate).where(InstructorRate.instructor_id == account.operations_id))
        else:
            rate = db.scalar(select(StaffRate).where(StaffRate.staff_id == account.operations_id))
        assert rate.hourly_rate == Decimal("375.50")
    assert temporary not in owner.get("/auth/accounts").text
    email = {"email": info["email"]}
    assert employee.post("/auth/login", json={**email, "password": temporary}).json()["must_change_password"]
    assert employee.get("/auth/directory").status_code == 403
    assert employee.put("/auth/password", json={"current_password": temporary, "new_password": PASSWORD}).status_code == 204
    assert employee.post("/auth/login", json={**email, "password": temporary}).status_code == 401
    assert not employee.post("/auth/login", json={**email, "password": PASSWORD}).json()["must_change_password"]
    assert employee.post("/auth/employees", json=info).status_code == 403
    reset = owner.post(f"/auth/employees/{credential['account_id']}/temporary-password")
    assert reset.status_code == 200
    assert employee.get("/auth/me").status_code == 401
    assert reset_session.post("/auth/login", json={**email, "password": reset.json()["password"]}).json()["must_change_password"]


def test_password_reset_is_private_single_use_and_revokes_sessions(onboarding, monkeypatch):
    sessions, settings, owner, visitor, other = onboarding
    login = {"email": "owner@example.com", "password": PASSWORD}
    assert owner.post("/auth/owner-setup", json={**login, "display_name": "Owner", "setup_code": SETUP_CODE}).status_code == 201
    assert owner.post("/auth/login", json=login).status_code == 200
    address = {"email": login["email"]}
    assert visitor.post("/auth/forgot-password", json=address).status_code == 503
    settings.public_app_url = HttpUrl("http://localhost:8199")
    settings.smtp_host = "localhost"
    settings.smtp_sender = "recovery@example.com"
    settings.smtp_security = "local"
    settings.app_env = "development"
    sent = []
    monkeypatch.setattr("app.modules.identity.recovery.send_reset_link",
                        lambda settings, email, token: sent.append((email, token)))

    known = visitor.post("/auth/forgot-password", json=address)
    unknown = visitor.post("/auth/forgot-password", json={"email": "unknown@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert visitor.post("/auth/forgot-password", json=address).status_code == 202
    assert len(sent) == 1
    email, token = sent[0]
    assert email == login["email"] and token not in known.text
    with sessions() as db:
        reset = db.scalar(select(PasswordReset))
        assert reset and reset.token_digest != token

    reset_data = {"token": token, "password": "firstgear recovered owner password"}
    assert visitor.post("/auth/reset-password", json=reset_data).status_code == 204
    assert other.post("/auth/reset-password", json=reset_data).status_code == 400
    assert owner.get("/auth/me").status_code == 401
    assert owner.post("/auth/login", json=login).status_code == 401
    assert other.post("/auth/login", json={**address, "password": reset_data["password"]}).status_code == 200
