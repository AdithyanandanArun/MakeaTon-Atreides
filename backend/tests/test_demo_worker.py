from threading import Event

from fastapi.testclient import TestClient

from app.main import app
from app.modules.notifications import demo


def test_worker_opt_in_and_restart(monkeypatch):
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
        assert not calls
    monkeypatch.setenv("FIRSTGEAR_EMBEDDED_WORKER", "1")
    for _ in range(2):
        ran.clear()
        with TestClient(app):
            assert ran.wait(3)
    assert calls == [True] * 2
