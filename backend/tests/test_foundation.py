"""Verify API contracts without requiring a running database."""
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.api.contracts import Page
from app.api.router import api_router
from app.core.errors import install_error_handlers
from app.core.pagination import Pagination
from app.db.session import get_db
from app.main import app


def test_health_and_unavailable_database():
    class OfflineSession:
        def execute(self, statement):
            raise OperationalError("SELECT 1", {}, Exception("private connection details"))

    app.dependency_overrides[get_db] = OfflineSession
    try:
        with TestClient(app) as client:
            assert client.get("/health").json() == {"status": "ok"}
            response = client.get("/health/db")
            assert response.status_code == 503
            assert response.json() == {
                "error": {"code": "http_503", "message": "Database unavailable."}
            }
    finally:
        app.dependency_overrides.pop(get_db)


def test_pagination_and_validation_contract():
    example = FastAPI()
    install_error_handlers(example)

    @example.get("/items", responses=api_router.responses)
    def items(params: Pagination = Depends()) -> Page[int]:
        return Page(items=[params.offset], page=params.page, page_size=params.page_size, total=101)

    with TestClient(example) as client:
        assert client.get("/items?page=3").json() == {
            "items": [40], "page": 3, "page_size": 20, "total": 101
        }
        for query in ("page=0", "page_size=101", "page_size=0"):
            response = client.get(f"/items?{query}")
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "validation_error"
        errors = example.openapi()["paths"]["/items"]["get"]["responses"]["422"]
        assert errors["content"]["application/json"]["schema"]["$ref"].endswith("/ErrorResponse")
