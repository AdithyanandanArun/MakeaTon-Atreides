"""Maintain private upload versions and verified document requirements."""

from datetime import datetime
from zoneinfo import ZoneInfo
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from app.integrations.document_storage import validate_image
from app.modules.notifications.service import notify_student
from sqlalchemy.orm import Session

from app.modules.audit.service import record_change
from app.modules.documents.models import Document, DocumentKind, DocumentReview
from app.modules.documents.schemas import DocumentView, ReviewDecision
from app.modules.identity.models import Account
from app.modules.students.models import Student

SCHOOL = ZoneInfo("Asia/Kolkata")
APPLICATION_PROOFS = (DocumentKind.IDENTITY, DocumentKind.ADDRESS)


def current_documents(db: Session, student_id: int) -> dict[str, Document]:
    ranked = select(
        Document.id,
        func.row_number().over(
            partition_by=Document.kind,
            order_by=(Document.created_at.desc(), Document.id.desc()),
        ).label("position"),
    ).where(Document.student_id == student_id).subquery()
    rows = db.scalars(select(Document).join(ranked, ranked.c.id == Document.id)
                      .where(ranked.c.position == 1).order_by(Document.kind))
    return {row.kind: row for row in rows}


def document_history(db: Session, student_id: int) -> list[Document]:
    return list(db.scalars(select(Document).where(Document.student_id == student_id)
                           .order_by(Document.kind, Document.created_at.desc(), Document.id.desc())))


def effective_status(document: Document) -> str:
    if (document.status == "verified" and document.expires_on
            and document.expires_on < datetime.now(SCHOOL).date()):
        return "expired"
    return document.status


def verified_documents(db: Session, student_id: int) -> dict[str, Document]:
    return {kind: row for kind, row in current_documents(db, student_id).items()
            if effective_status(row) == "verified"}


def view(document: Document) -> DocumentView:
    return DocumentView.model_validate(document).model_copy(update={"status": effective_status(document)})


def lock_student(db: Session, student_id: int) -> None:
    db.execute(select(Student.id).where(Student.id == student_id).with_for_update()).scalar_one()


def upload(db: Session, student: Student, actor: Account, kind: DocumentKind,
           file_data: tuple[str, str, bytes]) -> Document:
    filename, media_type, content = file_data
    if kind == DocumentKind.PHOTO:
        validate_image(content)
    lock_student(db, student.id)
    document = Document(
        student_id=student.id, uploader_id=actor.id, kind=kind, filename=filename,
        media_type=media_type, content=content, created_at=(func.clock_timestamp() if db.bind.dialect.name == "postgresql"
                    else datetime.now(SCHOOL)),
    )
    db.add(document)
    db.flush()
    record_change(db, actor.id, "document.uploaded", "document", document.id)
    db.commit()
    return document


def get_document(db: Session, student_id: int, document_id: UUID) -> Document:
    document = db.scalar(select(Document).filter_by(id=document_id, student_id=student_id))
    if document is None:
        raise HTTPException(404, "Document not found.")
    return document


def review(db: Session, document: Document, actor: Account, decision: ReviewDecision) -> Document:
    lock_student(db, document.student_id)
    latest = current_documents(db, document.student_id).get(document.kind)
    db.refresh(document, ["status", "expires_on"])
    if latest is None or latest.id != document.id:
        raise HTTPException(409, "Review the latest upload for this document type.")
    if decision.expires_on and decision.expires_on < datetime.now(SCHOOL).date():
        raise HTTPException(422, "The expiry date has already passed.")
    if document.status == decision.status and document.expires_on == decision.expires_on:
        previous = db.scalar(select(DocumentReview).filter_by(document_id=document.id)
                             .order_by(DocumentReview.id.desc()).limit(1))
        if previous is not None and previous.reason == decision.reason:
            return document
    document.status = decision.status
    document.expires_on = decision.expires_on
    notify_student(db, document.student_id, "document_review", "Document reviewed",
                   f"{document.kind.replace('_', ' ')}: {decision.status}.")
    record_change(db, actor.id, "document." + decision.status, "document", document.id)
    db.add(DocumentReview(
        document_id=document.id, reviewer_id=actor.id, status=decision.status,
        reason=decision.reason, expires_on=decision.expires_on,
    ))
    db.commit()
    return document
