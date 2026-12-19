"""Define upload metadata, checklists and review decisions."""

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from app.modules.documents.models import DocumentKind


class ReviewDecision(BaseModel):
    status: Literal["verified", "rejected"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)] | None = None
    expires_on: date | None = None

    @model_validator(mode="after")
    def validate_decision(self):
        if self.status == "rejected" and (self.reason is None or self.expires_on is not None):
            raise ValueError("Rejected documents need a reason and cannot have an expiry date.")
        return self


class DocumentView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    kind: DocumentKind
    filename: str
    media_type: str
    status: str
    expires_on: date | None
    created_at: datetime


class ReviewView(ReviewDecision):
    model_config = ConfigDict(from_attributes=True)
    reviewed_at: datetime


class DocumentChecklist(BaseModel):
    required: list[DocumentKind]
    missing: list[DocumentKind]
    documents: list[DocumentView]
