"""Enquiry API contracts: list/create at /enquiries, reminders at /enquiries/reminders,
conversion reporting at /enquiries/conversions/by-source, patch leads, and convert
open leads to reusable trial/enrolment student profiles.
"""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AwareDatetime
from app.api.contracts import Page
from app.api.dependencies import OperationsUser, DatabaseSession
from app.core.pagination import Pagination
from app.modules.enquiries import service
from app.modules.enquiries.schemas import (
    ConversionFunnel,
    ConversionReport,
    EnquiryConvert,
    EnquiryCreate,
    EnquiryRead,
    EnquirySource,
    EnquiryUpdate,
)

router = APIRouter(prefix="/enquiries", tags=["enquiries"])


def authorize_staff(user: OperationsUser) -> None:
    if user.role not in {"manager", "staff"}:
        raise HTTPException(status_code=403, detail="Only staff can manage enquiries.")


def translate_service_error(error: Exception) -> HTTPException:
    if isinstance(error, service.EnquiryNotFound):
        return HTTPException(status_code=404, detail="Enquiry not found.")
    if isinstance(error, service.EnquiryConflict):
        return HTTPException(status_code=409, detail=str(error))
    raise error


@router.get("/reminders", response_model=Page[EnquiryRead])
def reminders(
    db: DatabaseSession,
    user: OperationsUser,
    pagination: Pagination = Depends(),
    due_before: Annotated[datetime | None, Query()] = None,
) -> Page[EnquiryRead]:
    authorize_staff(user)
    try:
        cutoff = service.reminder_cutoff(due_before)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    rows, total = service.list_enquiries(
        db, offset=pagination.offset, limit=pagination.page_size, due_before=cutoff
    )
    return Page(items=rows, page=pagination.page, page_size=pagination.page_size, total=total)


@router.get("/conversions/by-source", response_model=ConversionReport)
def conversions_by_source(db: DatabaseSession, user: OperationsUser) -> ConversionReport:
    authorize_staff(user)
    return service.conversion_report(db)


@router.get("/conversions/funnel", response_model=ConversionFunnel)
def conversion_funnel(
    db: DatabaseSession,
    user: OperationsUser,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
) -> ConversionFunnel:
    """Enquiry-to-enrolment and trial-to-enrolment rates for enquiries created in [since, until)."""
    authorize_staff(user)
    if since is not None and until is not None and since >= until:
        raise HTTPException(status_code=422, detail="The start of the period must be before its end.")
    return service.conversion_funnel(db, since, until)


@router.get("", response_model=Page[EnquiryRead])
def list_enquiries(
    db: DatabaseSession,
    user: OperationsUser,
    pagination: Pagination = Depends(),
    status: Annotated[Literal["open", "closed", "converted"] | None, Query()] = None,
    source: Annotated[EnquirySource | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=160)] = None,
) -> Page[EnquiryRead]:
    authorize_staff(user)
    rows, total = service.list_enquiries(
        db,
        offset=pagination.offset,
        limit=pagination.page_size,
        status=status,
        source=source,
        search=q,
    )
    return Page(items=rows, page=pagination.page, page_size=pagination.page_size, total=total)


@router.post("", response_model=EnquiryRead, status_code=201)
def create_enquiry(payload: EnquiryCreate, db: DatabaseSession, user: OperationsUser) -> EnquiryRead:
    authorize_staff(user)
    return service.create_enquiry(db, payload, user.id)


@router.get("/{enquiry_id}", response_model=EnquiryRead)
def get_enquiry(enquiry_id: int, db: DatabaseSession, user: OperationsUser) -> EnquiryRead:
    authorize_staff(user)
    try:
        return service.get_enquiry(db, enquiry_id)
    except service.EnquiryNotFound as error:
        raise translate_service_error(error) from error


@router.patch("/{enquiry_id}", response_model=EnquiryRead)
def update_enquiry(
    enquiry_id: int, payload: EnquiryUpdate, db: DatabaseSession, user: OperationsUser
) -> EnquiryRead:
    authorize_staff(user)
    try:
        return service.update_enquiry(db, enquiry_id, payload)
    except (service.EnquiryNotFound, service.EnquiryConflict) as error:
        raise translate_service_error(error) from error


@router.post("/{enquiry_id}/convert", response_model=EnquiryRead)
def convert_enquiry(
    enquiry_id: int, payload: EnquiryConvert, db: DatabaseSession, user: OperationsUser
) -> EnquiryRead:
    authorize_staff(user)
    try:
        return service.convert_enquiry(
            db, enquiry_id, payload.kind, student_id=payload.student_id, create_new=payload.create_new
        )
    except (service.EnquiryNotFound, service.EnquiryConflict) as error:
        raise translate_service_error(error) from error
