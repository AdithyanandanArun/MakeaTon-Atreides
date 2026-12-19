"""Expose management-only audit filters and instructor account mapping."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import AwareDatetime
from sqlalchemy import func, select

from app.api.contracts import Page
from app.api.dependencies import DatabaseSession, require_roles
from app.core.pagination import Pagination
from app.modules.audit.models import AuditEvent
from app.modules.audit.schemas import EventView, InstructorLinkInput
from app.modules.audit.service import link_instructor
from app.modules.identity.models import Account, Role

router = APIRouter(prefix="/audit", tags=["audit"])
AuditActor = Annotated[Account, Depends(require_roles(Role.ADMINISTRATOR, Role.MANAGER))]
AdminActor = Annotated[Account, Depends(require_roles(Role.ADMINISTRATOR))]
Paged = Annotated[Pagination, Depends()]


@router.get("", response_model=Page[EventView])
def history(db: DatabaseSession, actor: AuditActor, page: Paged, actor_id: UUID | None = None,
            action: Annotated[str | None, Query(max_length=64)] = None,
            target_type: Annotated[str | None, Query(max_length=32)] = None,
            target_id: Annotated[str | None, Query(max_length=64)] = None,
            since: AwareDatetime | None = None, until: AwareDatetime | None = None):
    query = select(AuditEvent)
    for field, value in ((AuditEvent.actor_id, actor_id), (AuditEvent.action, action),
                         (AuditEvent.target_type, target_type), (AuditEvent.target_id, target_id)):
        if value is not None:
            query = query.where(field == value)
    if since is not None:
        query = query.where(AuditEvent.occurred_at >= since)
    if until is not None:
        query = query.where(AuditEvent.occurred_at < until)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(query.order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
                       .offset(page.offset).limit(page.page_size))
    return Page[EventView](items=[EventView.model_validate(item) for item in items],
                           page=page.page, page_size=page.page_size, total=total or 0)


@router.put("/instructor-links/{account_id}", status_code=204)
def instructor_link(account_id: UUID, data: InstructorLinkInput, db: DatabaseSession, actor: AdminActor):
    link_instructor(db, actor, account_id, data.instructor_id)
