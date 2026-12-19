"""Manage explicit guardian links and build the parent's scoped read model.

Every parent read re-checks an active link, so a revoked link stops access on
the next request even if the guardian's session is still valid. Responses never
include other learners, instructors, vehicles, pickup details or documents.
"""

from datetime import UTC, datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.modules.audit.service import record_change
from app.modules.billing.models import Invoice
from app.modules.families.schemas import (
    ChildSummary,
    CompletedSessions,
    InvoiceView,
    LicenceView,
    ParentDashboard,
    RegistrationSummary,
    SessionView,
)
from app.modules.identity import invitations
from app.modules.identity.models import (
    Account,
    AccountInvitation,
    OperationsAccount,
    ParentLink,
    Role,
)
from app.modules.licensing.models import Application
from app.modules.scheduling.models import Booking
from app.modules.students.models import Registration, Student
from app.modules.students.phone import digits_only
from app.modules.students.schemas import GuardianInvitationInput, GuardianLinkView
from app.modules.students.service import PENDING

UPCOMING_LIMIT = 20


def now() -> datetime:
    return datetime.now(UTC)


def active_link(db: Session, parent_profile_id: int, student_id: int) -> ParentLink | None:
    return db.scalar(select(ParentLink).where(
        ParentLink.parent_profile_id == parent_profile_id, ParentLink.student_id == student_id,
        ParentLink.status == "active",
    ))


def student_or_404(db: Session, student_id: int) -> Student:
    student = db.get(Student, student_id)
    if student is None:
        raise HTTPException(404, "Student profile not found.")
    return student


def _registration_summaries(db: Session, student_ids: list[int]) -> dict[int, list[RegistrationSummary]]:
    grouped: dict[int, list[RegistrationSummary]] = {student_id: [] for student_id in student_ids}
    if not student_ids:
        return grouped
    for row in db.scalars(select(Registration).where(Registration.student_id.in_(student_ids))
                          .order_by(Registration.student_id, Registration.id)):
        grouped[row.student_id].append(RegistrationSummary(
            id=row.id, category=row.category, status=row.status, course_id=row.course_id,
            pending_requirements=PENDING.get(row.status, []),
        ))
    return grouped


def _links_view(db: Session, rows) -> list[GuardianLinkView]:
    profile_ids = [profile.id for _, profile in rows]
    activated = set(db.scalars(select(Account.operations_id).where(
        Account.operations_id.in_(profile_ids), Account.role == Role.PARENT)))
    return [
        GuardianLinkView(
            id=link.id, student_id=link.student_id, parent_name=profile.name, parent_email=profile.email,
            relation=link.relation, status=link.status, authorized_by=link.authorized_by,
            consent_note=link.consent_note, activated=profile.id in activated,
            created_at=link.created_at, revoked_at=link.revoked_at,
        )
        for link, profile in rows
    ]


def guardian_views(db: Session, student_id: int) -> list[GuardianLinkView]:
    rows = db.execute(
        select(ParentLink, OperationsAccount)
        .join(OperationsAccount, OperationsAccount.id == ParentLink.parent_profile_id)
        .where(ParentLink.student_id == student_id).order_by(ParentLink.id)
    ).all()
    return _links_view(db, rows)


def _grant(db: Session, actor: Account, student: Student, parent_profile_id: int,
           relation: str, authorized_by: str, consent_note: str | None) -> ParentLink:
    link = db.scalar(select(ParentLink).where(
        ParentLink.parent_profile_id == parent_profile_id, ParentLink.student_id == student.id,
    ).with_for_update())
    if link is not None and link.status == "active":
        raise HTTPException(409, "This guardian is already linked to this learner.")
    if link is None:
        link = ParentLink(parent_profile_id=parent_profile_id, student_id=student.id, relation=relation,
                          status="active", authorized_by=authorized_by, authorized_by_account_id=actor.id,
                          consent_note=consent_note)
        db.add(link)
    else:
        link.status = "active"
        link.relation = relation
        link.authorized_by = authorized_by
        link.authorized_by_account_id = actor.id
        link.consent_note = consent_note
        link.revoked_at = None
        link.revoked_by_account_id = None
    db.flush()
    record_change(db, actor.id, "guardian_link.granted", "parent_link", link.id)
    return link


def grant_existing_guardian(db: Session, actor: Account, student: Student, parent_email: str, relation: str,
                            *, authorized_by: str, consent_note: str | None = None) -> ParentLink:
    account = db.scalar(select(Account).where(
        Account.email == parent_email.casefold(), Account.role == Role.PARENT, Account.active.is_(True),
    ))
    if account is None:
        raise HTTPException(409, "No active guardian account uses that email. Ask the school to send a guardian invitation.")
    return _grant(db, actor, student, account.operations_id, relation, authorized_by, consent_note)


def invite_guardian(db: Session, actor: Account, student: Student,
                    data: GuardianInvitationInput) -> tuple[ParentLink, AccountInvitation, str]:
    email = data.email.casefold() if data.email else None
    if email and (db.scalar(select(Account.id).where(Account.email == email))
                  or db.scalar(select(OperationsAccount.id).where(OperationsAccount.email == email))):
        raise HTTPException(409, "An account already uses that email address.")
    profile = OperationsAccount(name=data.display_name, role="parent")
    db.add(profile)
    db.flush()
    link = ParentLink(
        parent_profile_id=profile.id, student_id=student.id, relation=data.relation, status="active",
        authorized_by="staff", authorized_by_account_id=actor.id, consent_note=data.consent_note,
        contact_phone=digits_only(data.phone) if data.phone else None,
    )
    db.add(link)
    db.flush()
    invitation, token = invitations.issue(db, profile, "parent", actor.id, email=email)
    record_change(db, actor.id, "guardian_link.granted", "parent_link", link.id)
    return link, invitation, token


def revoke(db: Session, actor: Account, student_id: int, link_id: int) -> None:
    link = db.scalar(select(ParentLink).where(
        ParentLink.id == link_id, ParentLink.student_id == student_id,
    ).with_for_update())
    if link is None:
        raise HTTPException(404, "Guardian link not found.")
    if link.status == "active":
        link.status = "revoked"
        link.revoked_at = now()
        link.revoked_by_account_id = actor.id
        record_change(db, actor.id, "guardian_link.revoked", "parent_link", link.id)
    db.commit()


def linked_children(db: Session, parent: Account) -> list[ChildSummary]:
    rows = db.execute(
        select(ParentLink, Student, OperationsAccount)
        .join(Student, Student.id == ParentLink.student_id)
        .join(OperationsAccount, OperationsAccount.id == Student.id)
        .where(ParentLink.parent_profile_id == parent.operations_id, ParentLink.status == "active")
        .order_by(OperationsAccount.name, Student.id)
    ).all()
    registrations = _registration_summaries(db, [student.id for _, student, _ in rows])
    return [
        ChildSummary(student_id=student.id, display_name=profile.name, relation=link.relation,
                     registrations=registrations[student.id])
        for link, student, profile in rows
    ]


def child_dashboard(db: Session, parent: Account, student_id: int) -> ParentDashboard:
    link = active_link(db, parent.operations_id, student_id)
    if link is None:
        raise HTTPException(404, "Learner not found.")
    student = student_or_404(db, student_id)
    profile = db.get(OperationsAccount, student_id)
    upcoming = db.scalars(select(Booking).where(
        Booking.student_id == student_id, Booking.start_at >= now(),
        Booking.status.in_(("confirmed", "attended")), Booking.kind != "maintenance",
    ).order_by(Booking.start_at, Booking.id).limit(UPCOMING_LIMIT)).all()
    licences = db.scalars(select(Application).where(Application.student_id == student_id)
                          .order_by(Application.id)).all()
    invoices = db.scalars(select(Invoice).where(Invoice.student_id == student_id)
                          .order_by(Invoice.created_at.desc(), Invoice.id.desc()).limit(UPCOMING_LIMIT)).all()
    return ParentDashboard(
        student_id=student.id, display_name=profile.name, relation=link.relation,
        registrations=_registration_summaries(db, [student.id])[student.id],
        test_result=student.test_result, test_at=student.test_at,
        completed_sessions=CompletedSessions(
            practical=_completed_count(db, student_id, "practical"),
            trial=_completed_count(db, student_id, "trial"),
            test=_completed_count(db, student_id, "test"),
        ),
        upcoming_sessions=[SessionView(id=row.id, kind=row.kind, category=row.category, start_at=row.start_at,
                                       end_at=row.end_at, status=row.status) for row in upcoming],
        licence_applications=[LicenceView(category=row.category, kind=row.kind, status=row.status)
                              for row in licences],
        invoices=[InvoiceView(payer_document_id=row.id if row.payer_id == parent.operations_id else None,
                              invoice_number=row.invoice_number, course_name=row.course_name,
                              category=row.category, total_amount=Decimal(row.total_amount),
                              status=row.status, due_at=row.due_at) for row in invoices],
        generated_at=now(),
    )


def _completed_count(db: Session, student_id: int, kind: str) -> int:
    return db.scalar(select(func.count()).select_from(Booking).where(
        Booking.student_id == student_id, Booking.kind == kind, Booking.status == "completed",
    )) or 0
