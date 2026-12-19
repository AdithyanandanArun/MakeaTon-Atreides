import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.dependencies import current_user
from app.core.errors import install_error_handlers
from app.core.http_policy import RequestPolicy
from app.main import app
from app.modules.identity.models import Role


def test_unhandled_exception_links_safe_reference(caplog):
    probe = FastAPI()
    probe.add_middleware(RequestPolicy, api_prefix="/api")
    install_error_handlers(probe)

    @probe.get("/api/probe")
    def fail():
        raise RuntimeError("secret-example")

    response = TestClient(probe, raise_server_exceptions=False).get("/api/probe")
    assert response.status_code == 500
    reference = response.headers["x-request-id"]
    assert response.json()["error"]["reference"] == reference
    assert "secret-example" not in caplog.text + response.text
    assert reference in caplog.text


def test_frontend_event_is_authenticated_and_private(monkeypatch, caplog):
    client = TestClient(app)
    path = "/api/v1/monitoring/frontend-crash"
    assert client.post(path).status_code == 401
    monkeypatch.setitem(app.dependency_overrides, current_user, lambda: SimpleNamespace(role=Role.STUDENT))
    response = client.post(path, json={"untrusted": "sensitive-example"})
    assert response.status_code == 200
    reference = response.json()["reference"]
    assert "sensitive-example" not in caplog.text
    assert any(json.loads(r.message).get("request_id") == reference
               for r in caplog.records if '"frontend_crash"' in r.message)
