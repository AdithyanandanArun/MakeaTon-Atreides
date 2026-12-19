"""Supply per-request identities to isolated learning router tests."""
from secrets import token_urlsafe
import pytest
from fastapi import HTTPException, Request
from app.api.learning import AuthenticatedUser, get_current_user
from app.main import app

actors = {}


def create_access_token(**fields):
    token = token_urlsafe()
    actors[token] = AuthenticatedUser(**fields)
    return token


@pytest.fixture
def learning_session(monkeypatch):
    def actor(request: Request):
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        if token not in actors:
            raise HTTPException(401, "Authentication required.")
        return actors[token]

    monkeypatch.setitem(app.dependency_overrides, get_current_user, actor)
    yield
    actors.clear()
