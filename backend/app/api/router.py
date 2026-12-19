"""Collect domain routers under the configured API prefix in app.main.

Domain owners register real routers here after contracts and permissions are
reviewed. Empty placeholder modules do not pretend to implement endpoints.
"""
import json
import logging

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import CurrentUser

from app.api.contracts import ErrorResponse
from app.core.security import validate_request_origin
from app.modules.automation.router import router as automation_router
from app.modules.audit.router import router as audit_router
from app.modules.identity.router import router as identity_router
from app.modules.identity.temporary import router as temporary_router

from app.modules.documents.router import router as document_router
from app.modules.licensing.router import router as licensing_router
from app.modules.students.router import router as student_router

from app.modules.billing import api as billing_api
from app.modules.courses import api as courses_api
from app.modules.enquiries import api as enquiries_api
from app.modules.fleet import api as fleet_api
from app.modules.instructors import api as instructors_api
from app.modules.reports import api as reports_api
from app.modules.routes import api as routes_api
from app.modules.scheduling import api as scheduling_api
from app.modules.dashboard import api as dashboard_api
from app.modules.assessments import router as assessments_routes
from app.modules.dashboard import router as dashboard_routes
from app.modules.learning import router as learning_routes
from app.modules.notifications import router as notifications_routes
from app.modules.fleet import logbook

from app.modules.recovery.router import router as recovery_router

from app.modules.operations.router import router as today_router

from app.modules.scheduling.policy import router as policy_router

from app.modules.notifications.jobs import router as jobs_router

from app.modules.billing.gateway import router as checkout_router
from app.modules.notifications.whatsapp import router as whatsapp_router

api_router = APIRouter(dependencies=[Depends(validate_request_origin)], responses={
    code: {"model": ErrorResponse}
    for code in (400, 401, 403, 404, 409, 413, 415, 422, 500, 503)
})

api_router.include_router(identity_router)
api_router.include_router(temporary_router)
api_router.include_router(student_router)
api_router.include_router(document_router)
api_router.include_router(licensing_router)
api_router.include_router(audit_router)
api_router.include_router(billing_api.router)
api_router.include_router(courses_api.router)
api_router.include_router(enquiries_api.router)
api_router.include_router(fleet_api.router)
api_router.include_router(instructors_api.router)
api_router.include_router(reports_api.router)
api_router.include_router(routes_api.router)
api_router.include_router(scheduling_api.router)
api_router.include_router(dashboard_api.router)
api_router.include_router(assessments_routes.router)
api_router.include_router(dashboard_routes.router)
api_router.include_router(learning_routes.router)
api_router.include_router(notifications_routes.router)
api_router.include_router(logbook.router)

api_router.include_router(automation_router)
api_router.include_router(recovery_router)
api_router.include_router(today_router)
api_router.include_router(policy_router)
api_router.include_router(jobs_router)
api_router.include_router(checkout_router)
api_router.include_router(whatsapp_router)

@api_router.post("/monitoring/frontend-crash", tags=["monitoring"])
def report_frontend_crash(request: Request, account: CurrentUser):
    """Accept no crash payload: stacks, URLs and form values can contain private data."""
    reference = request.state.request_id
    logging.getLogger("firstgear.http").warning(json.dumps({
        "event": "frontend_crash", "request_id": reference, "role": account.role.value,
    }))
    return {"reference": reference}
