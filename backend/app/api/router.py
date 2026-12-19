"""Collect domain routers under the configured API prefix in app.main."""
from fastapi import APIRouter

from app.api.contracts import ErrorResponse
from app.modules.assessments.router import router as assessments_router
from app.modules.dashboard.router import router as dashboard_router
from app.modules.learning.router import router as learning_router
from app.modules.notifications.router import router as notifications_router

api_router = APIRouter(responses={
    code: {"model": ErrorResponse}
    for code in (400, 401, 403, 404, 409, 422, 500)
})
api_router.include_router(learning_router)
api_router.include_router(assessments_router)
api_router.include_router(notifications_router)
api_router.include_router(dashboard_router)
