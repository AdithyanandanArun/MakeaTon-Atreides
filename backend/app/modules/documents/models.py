"""Persist immutable upload versions and their staff review history."""

from datetime import date, datetime
from enum import StrEnum
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, LargeBinary, String, func
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.db.base import Base


class DocumentKind(StrEnum):
    IDENTITY = "identity"
    ADDRESS = "address"
    LEARNER_LICENCE = "learner_licence"
    DRIVING_LICENCE = "driving_licence"
    PHOTO = "photo"


class Document(Base):
    __tablename__ = "student_documents"
    __table_args__ = (Index("ix_student_documents_student_kind_created", "student_id", "kind", "created_at"),
                      Index("ix_student_documents_history", "student_id", "kind", "created_at", "id"))

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"))
    uploader_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    kind: Mapped[str] = mapped_column(String(30))
    filename: Mapped[str] = mapped_column(String(180))
    media_type: Mapped[str] = mapped_column(String(32))
    content: Mapped[bytes] = deferred(mapped_column(LargeBinary))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    expires_on: Mapped[date | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DocumentReview(Base):
    __tablename__ = "student_document_reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[UUID] = mapped_column(ForeignKey("student_documents.id"), index=True)
    reviewer_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    status: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str | None] = mapped_column(String(500))
    expires_on: Mapped[date | None]
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
