"""Build the framework app, CORS policy and honest infrastructure health checks.

Liveness works without PostgreSQL; readiness queries the configured database.
"""
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.contracts import ErrorResponse
from app.api.dependencies import DatabaseSession
from app.api.router import api_router
from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.http_policy import RequestPolicy, throttle_auth
from app.db.session import engine
from app.integrations import whatsapp
from app.integrations.notifications import adapter_registry
from app.modules.notifications import demo

settings = get_settings()
whatsapp.register_from_env(adapter_registry)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Release database pool resources during orderly process shutdown."""
    # The default access log prints raw paths, including invitation tokens.
    logging.getLogger("uvicorn.access").disabled = True
    async with demo.demo_worker():
        yield
    engine.dispose()


app = FastAPI(title=settings.app_name, version="0.1.0", debug=settings.debug,
              lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins,
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.add_middleware(RequestPolicy, api_prefix=settings.api_prefix)
install_error_handlers(app)
app.include_router(api_router, prefix=settings.api_prefix, dependencies=[Depends(throttle_auth)])


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    """Report process liveness without claiming database availability."""
    return {"status": "ok"}


@app.get("/health/db", tags=["system"], responses={503: {"model": ErrorResponse}})
def database_health(db: DatabaseSession) -> dict[str, str]:
    """Return 503 when PostgreSQL cannot answer a real SELECT 1 query."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Database unavailable.") from exc
    return {"status": "ok", "database": "connected"}


if settings.frontend_dist:
    class FrontendFiles(StaticFiles):
        async def get_response(self, path, scope):
            try:
                return await super().get_response(path, scope)
            except StarletteHTTPException as exc:
                # Preserve API/health 404s and missing asset errors.
                root = path.split("/", 1)[0]
                if exc.status_code != 404 or root in {"api", "health", "assets"}:
                    raise
                if "." in path.rsplit("/", 1)[-1]:
                    raise
                return await super().get_response("index.html", scope)

    app.mount("/", FrontendFiles(directory=settings.frontend_dist, html=True), name="frontend")
