"""Collect domain routers under the configured API prefix in app.main.

Domain owners register real routers here after contracts and permissions are
reviewed. Empty placeholder modules do not pretend to implement endpoints.
"""
from fastapi import APIRouter, Depends

from app.api.contracts import ErrorResponse
from app.core.security import validate_request_origin
from app.modules.audit.router import router as audit_router
from app.modules.identity.router import router as identity_router

from app.modules.documents.router import router as document_router
from app.modules.licensing.router import router as licensing_router
from app.modules.students.router import router as student_router

api_router = APIRouter(dependencies=[Depends(validate_request_origin)], responses={
    code: {"model": ErrorResponse}
    for code in (400, 401, 403, 404, 409, 413, 415, 422, 500, 503)
})

api_router.include_router(identity_router)
api_router.include_router(student_router)
api_router.include_router(document_router)
api_router.include_router(licensing_router)
api_router.include_router(audit_router)
