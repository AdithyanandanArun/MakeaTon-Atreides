"""Collect domain routers under the configured API prefix in app.main.

Domain owners register real routers here after contracts and permissions are
reviewed. Empty placeholder modules do not pretend to implement endpoints.
"""
from fastapi import APIRouter

from app.api.contracts import ErrorResponse

api_router = APIRouter(responses={
    code: {"model": ErrorResponse}
    for code in (400, 401, 403, 404, 409, 422, 500)
})
