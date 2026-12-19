"""Mount operations endpoints under the shared API prefix."""

from fastapi import APIRouter
from app.api.contracts import ErrorResponse
from app.modules.identity import api as identity
from app.modules.courses import api as courses
from app.modules.routes import api as routes
from app.modules.instructors import api as instructors

api_router = APIRouter(
    responses={
        code: {"model": ErrorResponse} for code in (400, 401, 403, 404, 409, 422, 500)
    }
)
from app.modules.billing import api as billing
from app.modules.fleet import api as fleet
from app.modules.enquiries import api as enquiries
from app.modules.scheduling import api as scheduling
from app.modules.dashboard import api as dashboard
from app.modules.fleet import logbook
from app.modules.reports import api as reports

for module in (
    identity,
    courses,
    routes,
    instructors,
    billing,
    fleet,
    enquiries,
    scheduling,
    dashboard,
    logbook,
    reports,
):
    api_router.include_router(module.router)
