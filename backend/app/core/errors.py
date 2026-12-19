"""Register one safe error envelope for routers and request validation.

Never include submitted values, SQL errors or stack traces in public responses.
Unexpected failures are logged server-side for debugging by the team.
"""
import json
import logging
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

logger = logging.getLogger(__name__)


def install_error_handlers(app: FastAPI) -> None:
    """Attach shared handlers while preserving HTTP authentication headers."""
    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, headers=exc.headers,
                            content={"error": {"code": f"http_{exc.status_code}",
                                               "message": exc.detail}})

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = [{"field": ".".join(str(p) for p in error["loc"]),
                    "message": error["msg"]} for error in exc.errors()]
        return JSONResponse(status_code=422, content={"error": {
            "code": "validation_error", "message": "Check the submitted fields.",
            "details": details}})

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        reference = getattr(request.state, "request_id", None) or uuid4().hex
        logger.error(json.dumps({"event": "api_exception", "request_id": reference,
                                 "exception": type(exc).__name__}))
        return JSONResponse(status_code=500, headers={"Cache-Control": "private, no-store", "X-Request-ID": reference}, content={"error": {
            "code": "internal_error", "reference": reference, "message": "An unexpected error occurred."}})
