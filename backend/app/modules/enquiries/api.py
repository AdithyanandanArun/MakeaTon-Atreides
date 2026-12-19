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
from app.modules.enquiries.providers import ADAPTERS
from app.modules.enquiries.schemas import (
    ContactLog,
    ConversionFunnel,
    ConversionReport,
    EnquiryConvert,
    EnquiryCreate,
    EnquiryEventRead,
    EnquiryRead,
    EnquirySource,
    EnquiryUpdate,
    ImportRequest,
    ImportResult,
    ProviderRead,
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


@router.get("/matches", response_model=list[EnquiryRead])
def matching_enquiries(
    db: DatabaseSession,
    user: OperationsUser,
    phone: Annotated[str | None, Query(max_length=32)] = None,
    email: Annotated[str | None, Query(max_length=320)] = None,
    exclude_id: Annotated[int | None, Query(gt=0)] = None,
) -> list[EnquiryRead]:
    """Existing enquiries for the same phone number or email, so a desk can log a contact instead of a duplicate."""
    authorize_staff(user)
    return service.find_matches(db, phone=phone, email=email, exclude_id=exclude_id)


@router.get("/imports/providers", response_model=list[ProviderRead])
def import_providers(user: OperationsUser) -> list[ProviderRead]:
    authorize_staff(user)
    return [ProviderRead(key=a.key, label=a.label, source=a.source) for a in ADAPTERS.values()]


@router.post("/imports", response_model=ImportResult)
def import_enquiries(payload: ImportRequest, db: DatabaseSession, user: OperationsUser) -> ImportResult:
    """Import provider records; already-imported records and known contacts are reported, never duplicated."""
    authorize_staff(user)
    return service.import_leads(db, payload.provider, payload.records, user.id)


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
        return service.update_enquiry(db, enquiry_id, payload, user.id)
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


@router.get("/{enquiry_id}/history", response_model=Page[EnquiryEventRead])
def enquiry_history(
    enquiry_id: int, db: DatabaseSession, user: OperationsUser, pagination: Pagination = Depends()
) -> Page[EnquiryEventRead]:
    authorize_staff(user)
    try:
        rows, total = service.history(db, enquiry_id, offset=pagination.offset, limit=pagination.page_size)
    except service.EnquiryNotFound as error:
        raise translate_service_error(error) from error
    return Page(items=rows, page=pagination.page, page_size=pagination.page_size, total=total)


@router.post("/{enquiry_id}/contacts", response_model=EnquiryEventRead, status_code=201)
def log_contact(enquiry_id: int, payload: ContactLog, db: DatabaseSession, user: OperationsUser) -> EnquiryEventRead:
    """Record a call, message, e-mail or visit the desk handled outside the system."""
    authorize_staff(user)
    try:
        event = service.log_contact(db, enquiry_id, payload, user.id)
    except (service.EnquiryNotFound, service.EnquiryConflict) as error:
        raise translate_service_error(error) from error
    return EnquiryEventRead.model_validate(event).model_copy(update={"actor_name": user.name})
