"""Expose student licence status and staff appointment and result workflows."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select

from app.api.dependencies import CurrentUser, DatabaseSession
from app.integrations.rto.gateway import RtoGateway
from app.integrations.rto.manual import get_rto_gateway
from app.modules.documents import service as documents
from app.modules.documents.models import Document, DocumentKind
from app.modules.identity.models import Account
from app.modules.licensing import service
from app.modules.licensing.models import Application, ApplicationEvidence, LicenceKind
from app.modules.licensing.schemas import ApplicationView, Appointment, Eligibility, PrepareApplication, Result, Submission, VerifyLicence

from pydantic import BaseModel
from app.modules.students.models import Category
from app.modules.students.router import RegistrationStaff
from app.modules.students.service import get_student

RtoProvider = Annotated[RtoGateway, Depends(get_rto_gateway)]


class PaperworkPreview(BaseModel):
    display_name: str
    email: str
    phone: str
    verified_documents: list[str]
    missing_documents: list[str]


router = APIRouter(prefix="/students/{student_id}/licensing", tags=["licensing"])


@router.get("", response_model=list[ApplicationView])
def list_applications(student_id: int, db: DatabaseSession, actor: CurrentUser):
    get_student(db, student_id, actor)
    rows = db.scalars(select(Application).filter_by(student_id=student_id).order_by(Application.id))
    return [service.read_application(db, row) for row in rows]


@router.get("/eligibility/{category}", response_model=Eligibility)
def eligibility(student_id: int, category: Category, db: DatabaseSession, actor: CurrentUser,
                on: date | None = None):
    get_student(db, student_id, actor)
    return service.practical_eligibility(db, student_id, category, on=on)


@router.post("", response_model=ApplicationView)
def prepare(student_id: int, data: PrepareApplication, db: DatabaseSession, actor: RegistrationStaff):
    student = get_student(db, student_id, actor)
    return service.read_application(db, service.prepare(db, student, data, actor))


@router.get("/paperwork", response_model=PaperworkPreview)
def paperwork_preview(student_id: int, kind: LicenceKind, db: DatabaseSession,
                     actor: RegistrationStaff, response: Response):
    student = get_student(db, student_id, actor)
    account = db.get(Account, student.account_id)
    verified = documents.verified_documents(db, student.id)
    required = list(documents.APPLICATION_PROOFS)
    if kind == LicenceKind.DRIVING:
        required.append(DocumentKind.LEARNER_LICENCE)
    response.headers["Cache-Control"] = "private, no-store"
    return PaperworkPreview(
        display_name=account.display_name, email=account.email, phone=student.phone,
        verified_documents=[item for item in required if item in verified],
        missing_documents=[item for item in required if item not in verified],
    )


@router.get("/{application_id}/paperwork")
def paperwork_download(student_id: int, application_id: int, db: DatabaseSession, actor: RegistrationStaff):
    student = get_student(db, student_id, actor)
    application = service.get_application(db, student_id, application_id)
    account = db.get(Account, student.account_id)
    evidence = db.scalars(select(Document.kind).join(
        ApplicationEvidence, ApplicationEvidence.document_id == Document.id,
    ).filter(ApplicationEvidence.application_id == application.id).order_by(Document.kind)).all()
    detail = service.read_application(db, application)
    lines = [
        "FirstGear RTO preparation worksheet",
        f"Application #{application.id} | {application.kind} | {application.category}",
        f"Student: {account.display_name}",
        f"Email: {account.email}",
        f"Phone: {student.phone}",
        f"External reference: {application.external_reference or 'Pending manual submission'}",
        f"Status: {application.status}",
        "Documents selected at preparation: " + ", ".join(evidence),
    ]
    for attempt in detail.attempts:
        lines.append(f"Attempt {attempt.number}: {attempt.starts_at.isoformat()} | "
                     f"{attempt.location} | {attempt.outcome or 'Scheduled'}")
    return Response("\n".join(lines) + "\n", media_type="text/plain", headers={
        "Content-Disposition": f'attachment; filename="firstgear-application-{application.id}.txt"',
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@router.put("/{application_id}/submission", response_model=ApplicationView)
def record_submission(student_id: int, application_id: int, data: Submission,
                      db: DatabaseSession, actor: RegistrationStaff, gateway: RtoProvider):
    application = service.get_application(db, student_id, application_id, lock=True)
    service.record_submission(db, application, data.external_reference, gateway, actor)
    return service.read_application(db, application)


@router.post("/{application_id}/appointments", response_model=ApplicationView)
def schedule(student_id: int, application_id: int, data: Appointment,
             db: DatabaseSession, actor: RegistrationStaff):
    application = service.get_application(db, student_id, application_id, lock=True)
    service.schedule(db, application, data, actor)
    return service.read_application(db, application)


@router.put("/{application_id}/result", response_model=ApplicationView)
def result(student_id: int, application_id: int, data: Result,
           db: DatabaseSession, actor: RegistrationStaff):
    application = service.get_application(db, student_id, application_id, lock=True)
    service.record_result(db, application, data, actor)
    return service.read_application(db, application)


@router.put("/{application_id}/licence", response_model=ApplicationView)
def issue(student_id: int, application_id: int, data: VerifyLicence, db: DatabaseSession, actor: RegistrationStaff):
    application = service.get_application(db, student_id, application_id, lock=True)
    service.issue(db, application, data, actor)
    return service.read_application(db, application)
