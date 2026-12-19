"""Serve student-owned files and staff review endpoints."""

from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, File, Form, Response, UploadFile
from sqlalchemy import select

from app.api.dependencies import CurrentUser, DatabaseSession
from app.integrations.document_storage import read_upload
from app.modules.documents import service
from app.modules.documents.models import DocumentKind, DocumentReview
from app.modules.documents.schemas import DocumentChecklist, DocumentView, ReviewDecision, ReviewView
from app.modules.students.router import RegistrationStaff
from app.modules.students.service import get_student

router = APIRouter(prefix="/students/{student_id}/documents", tags=["documents"])


@router.get("", response_model=DocumentChecklist)
def checklist(student_id: int, db: DatabaseSession, actor: CurrentUser, response: Response):
    get_student(db, student_id, actor)
    docs = service.current_documents(db, student_id)
    response.headers["Cache-Control"] = "private, no-store"
    return DocumentChecklist(
        required=list(service.APPLICATION_PROOFS),
        missing=[kind for kind in DocumentKind
                 if (kind in service.APPLICATION_PROOFS and kind not in docs)
                 or (kind in docs and service.effective_status(docs[kind]) != "verified")],
        documents=[service.view(doc) for doc in docs.values()],
    )


@router.get("/history", response_model=list[DocumentView])
def document_history(student_id: int, db: DatabaseSession, actor: CurrentUser, response: Response):
    get_student(db, student_id, actor)
    response.headers["Cache-Control"] = "private, no-store"
    return [service.view(doc) for doc in service.document_history(db, student_id)]


@router.post("", response_model=DocumentView, status_code=201)
def upload(student_id: int, db: DatabaseSession, actor: CurrentUser,
           kind: Annotated[DocumentKind, Form()], file: Annotated[UploadFile, File()]):
    student = get_student(db, student_id, actor)
    return service.view(service.upload(db, student, actor, kind, read_upload(file.file, file.filename)))


@router.get("/{document_id}/file")
def download(student_id: int, document_id: UUID, db: DatabaseSession, actor: CurrentUser,
             preview: bool = False):
    get_student(db, student_id, actor)
    document = service.get_document(db, student_id, document_id)
    disposition = "inline" if preview else "attachment"
    return Response(document.content, media_type=document.media_type, headers={
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(document.filename, safe='')}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox; default-src 'none'",
    })


@router.get("/{document_id}/reviews", response_model=list[ReviewView])
def review_history(student_id: int, document_id: UUID, db: DatabaseSession, actor: CurrentUser):
    get_student(db, student_id, actor)
    service.get_document(db, student_id, document_id)
    return db.scalars(select(DocumentReview).filter_by(document_id=document_id)
                      .order_by(DocumentReview.id.desc())).all()


@router.put("/{document_id}/review", response_model=DocumentView)
def review(student_id: int, document_id: UUID, data: ReviewDecision,
           db: DatabaseSession, actor: RegistrationStaff):
    get_student(db, student_id, actor)
    return service.view(service.review(db, service.get_document(db, student_id, document_id), actor, data))
