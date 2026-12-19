"""Read models the parent may see. Keep them free of other people's identities and private files."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.modules.students.schemas import RegistrationSummary


class ChildSummary(BaseModel):
    student_id: int
    display_name: str
    relation: str
    registrations: list[RegistrationSummary]


class SessionView(BaseModel):
    id: int
    kind: str
    category: str
    start_at: datetime
    end_at: datetime
    status: str


class CompletedSessions(BaseModel):
    practical: int = Field(ge=0)
    trial: int = Field(ge=0)
    test: int = Field(ge=0)


class LicenceView(BaseModel):
    category: str
    kind: str
    status: str


class InvoiceView(BaseModel):
    payer_document_id: int | None = None
    invoice_number: str
    course_name: str
    category: str
    total_amount: Decimal
    status: str
    due_at: datetime | None


class ParentDashboard(BaseModel):
    student_id: int
    display_name: str
    relation: str
    registrations: list[RegistrationSummary]
    test_result: str | None
    test_at: datetime | None
    completed_sessions: CompletedSessions
    upcoming_sessions: list[SessionView]
    licence_applications: list[LicenceView]
    invoices: list[InvoiceView]
    generated_at: datetime
