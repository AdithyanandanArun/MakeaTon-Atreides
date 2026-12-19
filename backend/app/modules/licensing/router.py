"""Expose student licence status and staff appointment and result workflows."""

from datetime import date, datetime, time, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy import select

from app.api.dependencies import CurrentUser, DatabaseSession
from app.integrations.rto.gateway import RtoGateway
from app.integrations.rto.manual import get_rto_gateway
from app.modules.documents import service as documents
from app.modules.documents.models import Document, DocumentKind
from app.modules.identity.models import OperationsAccount
from app.modules.instructors.service import SCHOOL
from app.modules.licensing import service
from app.modules.licensing.models import (
    Application,
    ApplicationEvidence,
    LicenceKind,
    TestAttempt,
)
from app.modules.licensing.schemas import (
    ApplicationView,
    Appointment,
    CalendarEntry,
    CancelAppointment,
    Eligibility,
    ExistingLicence,
    LicenceReviewInput,
    PrepareApplication,
    Result,
    Submission,
    VerifyLicence,
)
from app.modules.students.models import Category
from app.modules.students.router import RegistrationStaff, StudentActor
from app.modules.students.service import get_student

RtoProvider = Annotated[RtoGateway, Depends(get_rto_gateway)]


class PaperworkPreview(BaseModel):
    display_name: str
    email: str
    phone: str
    verified_documents: list[str]
    missing_documents: list[str]


student_routes = APIRouter(prefix="/students/{student_id}/licensing", tags=["licensing"])


@student_routes.get("", response_model=list[ApplicationView])
def list_applications(student_id: int, db: DatabaseSession, actor: CurrentUser):
    get_student(db, student_id, actor)
    rows = db.scalars(select(Application).filter_by(student_id=student_id).order_by(Application.id))
    return [service.read_application(db, row) for row in rows]


@student_routes.get("/eligibility/{category}", response_model=Eligibility)
def eligibility(student_id: int, category: Category, db: DatabaseSession, actor: CurrentUser,
                on: date | None = None):
    get_student(db, student_id, actor)
    return service.practical_eligibility(db, student_id, category, on=on)


@student_routes.post("", response_model=ApplicationView)
def prepare(student_id: int, data: PrepareApplication, db: DatabaseSession, actor: RegistrationStaff):
    student = get_student(db, student_id, actor)
    return service.read_application(db, service.prepare(db, student, data, actor))


@student_routes.get("/paperwork", response_model=PaperworkPreview)
def paperwork_preview(student_id: int, kind: LicenceKind, db: DatabaseSession,
                     actor: RegistrationStaff, response: Response, category: Category | None = None):
    student = get_student(db, student_id, actor)
    account = db.get(OperationsAccount, student.id)
    verified = documents.verified_documents(db, student.id)
    required = list(documents.APPLICATION_PROOFS)
    if kind == LicenceKind.DRIVING:
        if category is None:
            raise HTTPException(422, "Select a category for driving licence paperwork.")
        required.append(DocumentKind.LEARNER_LICENCE)
        if not service.valid_licence(db, student.id, category, LicenceKind.LEARNER, datetime.now(SCHOOL).date()):
            verified.pop(DocumentKind.LEARNER_LICENCE, None)
    response.headers["Cache-Control"] = "private, no-store"
    return PaperworkPreview(
        display_name=account.name, email=account.email or "", phone=student.phone,
        verified_documents=[item for item in required if item in verified],
        missing_documents=[item for item in required if item not in verified],
    )


@student_routes.get("/{application_id}/paperwork")
def paperwork_download(student_id: int, application_id: int, db: DatabaseSession, actor: RegistrationStaff):
    student = get_student(db, student_id, actor)
    application = service.get_application(db, student_id, application_id)
    account = db.get(OperationsAccount, student.id)
    evidence = db.scalars(select(Document.kind).join(
        ApplicationEvidence, ApplicationEvidence.document_id == Document.id,
    ).filter(ApplicationEvidence.application_id == application.id).order_by(Document.kind)).all()
    detail = service.read_application(db, application)
    lines = [
        "FirstGear RTO preparation worksheet",
        f"Application #{application.id} | {application.kind} | {application.category}",
        f"Student: {account.name}",
        f"Email: {account.email or 'Not provided'}",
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


@student_routes.put("/{application_id}/submission", response_model=ApplicationView)
def record_submission(student_id: int, application_id: int, data: Submission,
                      db: DatabaseSession, actor: RegistrationStaff, gateway: RtoProvider):
    application = service.get_application(db, student_id, application_id, lock=True)
    service.record_submission(db, application, data.external_reference, gateway, actor)
    return service.read_application(db, application)


@student_routes.post("/{application_id}/appointments", response_model=ApplicationView)
def schedule(student_id: int, application_id: int, data: Appointment,
             db: DatabaseSession, actor: RegistrationStaff):
    application = service.get_application(db, student_id, application_id, lock=True)
    service.schedule(db, application, data, actor)
    return service.read_application(db, application)


@student_routes.put("/{application_id}/result", response_model=ApplicationView)
def result(student_id: int, application_id: int, data: Result,
           db: DatabaseSession, actor: RegistrationStaff):
    application = service.get_application(db, student_id, application_id, lock=True)
    service.record_result(db, application, data, actor)
    return service.read_application(db, application)


@student_routes.post("/{application_id}/review", response_model=ApplicationView)
def submit_review(student_id: int, application_id: int, data: LicenceReviewInput,
                  db: DatabaseSession, actor: StudentActor):
    student = get_student(db, student_id, actor)
    application = service.get_application(db, student.id, application_id, lock=True)
    service.submit_review(db, application, data, actor)
    return service.read_application(db, application)


@student_routes.put("/{application_id}/licence", response_model=ApplicationView)
def issue(student_id: int, application_id: int, data: VerifyLicence, db: DatabaseSession, actor: RegistrationStaff):
    application = service.get_application(db, student_id, application_id, lock=True)
    service.issue(db, application, data, actor)
    return service.read_application(db, application)

@student_routes.post("/existing", response_model=ApplicationView)
def record_existing(student_id: int, data: ExistingLicence, db: DatabaseSession, actor: RegistrationStaff):
    student = get_student(db, student_id, actor)
    return service.read_application(db, service.record_existing(db, student, data, actor))


@student_routes.put("/{application_id}/cancel", response_model=ApplicationView)
def cancel(student_id: int, application_id: int, data: CancelAppointment,
           db: DatabaseSession, actor: RegistrationStaff):
    application = service.get_application(db, student_id, application_id, lock=True)
    service.cancel(db, application, data, actor)
    return service.read_application(db, application)


router = APIRouter()
router.include_router(student_routes)


@router.get("/licensing/calendar", response_model=list[CalendarEntry], tags=["licensing"])
def calendar(start: date, end: date, db: DatabaseSession, actor: RegistrationStaff,
             offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500)):
    if start > end or (end - start).days > 365 or end == date.max:
        raise HTTPException(422, "Select a calendar range of up to 366 days.")
    rows = db.execute(select(TestAttempt, Application, OperationsAccount.name)
                      .join(Application, TestAttempt.application_id == Application.id)
                      .join(OperationsAccount, OperationsAccount.id == Application.student_id)
                      .where(TestAttempt.starts_at >= datetime.combine(start, time.min, tzinfo=SCHOOL),
                             TestAttempt.starts_at < datetime.combine(end + timedelta(days=1), time.min, tzinfo=SCHOOL))
                      .order_by(TestAttempt.starts_at, TestAttempt.id).offset(offset).limit(limit))
    return [CalendarEntry(student_id=application.student_id, student_name=name, application_id=application.id,
                          kind=application.kind, category=application.category,
                          **service.AttemptView.model_validate(attempt).model_dump())
            for attempt, application, name in rows]
