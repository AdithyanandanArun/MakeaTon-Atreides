"""Mount operations endpoints under the shared API prefix."""

from fastapi import APIRouter
from app.api.contracts import ErrorResponse
from app.modules.identity import api as identity

api_router = APIRouter(
    responses={
        code: {"model": ErrorResponse} for code in (400, 401, 403, 404, 409, 422, 500)
    }
)

for module in (
    identity,
):
    api_router.include_router(module.router)
