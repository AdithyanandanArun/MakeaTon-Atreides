"""Guardian endpoints. Mounted by the students router so every path stays under /students.

Route order matters: the literal `me` and `parent` segments are declared before
the `{student_id}` routes so they are never parsed as learner IDs.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import DatabaseSession, require_roles
from app.modules.families import service
from app.modules.families.schemas import ChildSummary, ParentDashboard
from app.modules.identity.models import REGISTRATION_ROLES, Account, Role
from app.modules.identity.schemas import InvitationIssued
from app.modules.students import service as student_service
from app.modules.students.schemas import (
    GuardianInvitationInput,
    GuardianInvitationResult,
    GuardianLinkInput,
    GuardianLinkView,
    StaffGuardianLinkInput,
)

router = APIRouter(tags=["guardians"])


def _commit_link(db: DatabaseSession) -> None:
    """A racing duplicate link must answer 409 like a visible duplicate, not as a server error."""
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "This guardian is already linked to this learner.") from exc
StudentActor = Annotated[Account, Depends(require_roles(Role.STUDENT))]
ParentActor = Annotated[Account, Depends(require_roles(Role.PARENT))]
RegistrationStaff = Annotated[Account, Depends(require_roles(*REGISTRATION_ROLES))]


@router.get("/me/guardians", response_model=list[GuardianLinkView])
def my_guardians(db: DatabaseSession, actor: StudentActor):
    return service.guardian_views(db, student_service.my_profile(db, actor).id)


@router.post("/me/guardians", status_code=201, response_model=GuardianLinkView)
def authorize_guardian(data: GuardianLinkInput, db: DatabaseSession, actor: StudentActor):
    """The learner authorizes an existing guardian account; access is visible and revocable."""
    student = student_service.my_profile(db, actor, lock=True)
    link = service.grant_existing_guardian(db, actor, student, data.parent_email, data.relation,
                                           authorized_by="student")
    _commit_link(db)
    return next(view for view in service.guardian_views(db, student.id) if view.id == link.id)


@router.delete("/me/guardians/{link_id}", status_code=204)
def revoke_my_guardian(link_id: int, db: DatabaseSession, actor: StudentActor):
    service.revoke(db, actor, student_service.my_profile(db, actor).id, link_id)
    return Response(status_code=204)


@router.get("/parent/children", response_model=list[ChildSummary])
def linked_children(db: DatabaseSession, actor: ParentActor):
    """Only learners with an active link appear; revoked or unknown learners are invisible."""
    return service.linked_children(db, actor)


@router.get("/parent/children/{student_id}", response_model=ParentDashboard)
def child_dashboard(student_id: int, db: DatabaseSession, actor: ParentActor):
    return service.child_dashboard(db, actor, student_id)


@router.get("/parent/children/{student_id}/invoices/{invoice_id}/document.pdf")
def payer_document(student_id: int, invoice_id: int, db: DatabaseSession, actor: ParentActor):
    from app.modules.billing.api import invoice_pdf
    from app.modules.billing.models import Invoice

    if service.active_link(db, actor.operations_id, student_id) is None:
        raise HTTPException(404, "Invoice not found.")
    invoice = db.get(Invoice, invoice_id)
    if not invoice or invoice.student_id != student_id or invoice.payer_id != actor.operations_id:
        raise HTTPException(404, "Invoice not found.")
    return invoice_pdf(db, invoice)


@router.get("/{student_id}/guardians", response_model=list[GuardianLinkView])
def student_guardians(student_id: int, db: DatabaseSession, actor: RegistrationStaff):
    service.student_or_404(db, student_id)
    return service.guardian_views(db, student_id)


@router.post("/{student_id}/guardians", status_code=201, response_model=GuardianLinkView)
def staff_authorize_guardian(student_id: int, data: StaffGuardianLinkInput, db: DatabaseSession,
                             actor: RegistrationStaff):
    """Staff record guardian consent given in person; the consent note is kept with the link."""
    student = service.student_or_404(db, student_id)
    link = service.grant_existing_guardian(db, actor, student, data.parent_email, data.relation,
                                           authorized_by="staff", consent_note=data.consent_note)
    _commit_link(db)
    return next(view for view in service.guardian_views(db, student_id) if view.id == link.id)


@router.post("/{student_id}/guardian-invitations", status_code=201, response_model=GuardianInvitationResult)
def invite_guardian(student_id: int, data: GuardianInvitationInput, db: DatabaseSession,
                    actor: RegistrationStaff):
    """Create a guardian profile linked to the learner and return a one-time activation token."""
    student = service.student_or_404(db, student_id)
    try:
        link, invitation, token = service.invite_guardian(db, actor, student, data)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "This guardian could not be created. Check the email address.") from exc
    view = next(view for view in service.guardian_views(db, student_id) if view.id == link.id)
    return GuardianInvitationResult(
        link=view,
        invitation=InvitationIssued(id=invitation.id, purpose="parent", token=token,
                                    expires_at=invitation.expires_at, email=invitation.email),
    )


@router.delete("/{student_id}/guardians/{link_id}", status_code=204)
def staff_revoke_guardian(student_id: int, link_id: int, db: DatabaseSession, actor: RegistrationStaff):
    service.student_or_404(db, student_id)
    service.revoke(db, actor, student_id, link_id)
    return Response(status_code=204)
