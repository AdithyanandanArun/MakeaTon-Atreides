from threading import Event

from fastapi.testclient import TestClient

from app.main import app
from app.modules.notifications import demo


def test_worker_auth_and_restart(monkeypatch):
    monkeypatch.delenv("FIRSTGEAR_JOB_TOKEN", raising=False)
    monkeypatch.delenv("FIRSTGEAR_EMBEDDED_WORKER", raising=False)
    ran = Event()
    calls = []

    def run(once):
        calls.append(once)
        ran.set()

    monkeypatch.setattr(demo.worker, "run", run)
    path = "/internal/jobs/run"
    with TestClient(app) as client:
        assert client.post(path).status_code == 404
        token = "x" * 40
        monkeypatch.setenv("FIRSTGEAR_JOB_TOKEN", token)
        assert client.post(path).status_code == 401
        assert client.post(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
        headers = {"Authorization": f"Bearer {token}"}
        with demo._lock:
            assert client.post(path, headers=headers).status_code == 202
        assert not calls
        assert client.post(path, headers=headers).status_code == 204
        assert calls == [True]
    monkeypatch.setenv("FIRSTGEAR_EMBEDDED_WORKER", "1")
    for _ in range(2):
        ran.clear()
        with TestClient(app):
            assert ran.wait(3)
    assert calls == [True] * 3
