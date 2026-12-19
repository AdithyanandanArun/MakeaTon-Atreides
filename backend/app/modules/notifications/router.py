"""Expose in-app notification centre, reminder emission and optional channel adapter status."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.contracts import Page
from app.api.dependencies import DatabaseSession
from app.api.learning import (
    STAFF_ROLES,
    AuthenticatedUser,
    CurrentUser,
    assert_student_self_or_staff,
    require_roles,
)
from app.core.pagination import Pagination
from app.modules.notifications import calls, service
from app.modules.notifications.schemas import (
    AdapterStatusRead,
    NotificationCreate,
    NotificationEmitResponse,
    NotificationEventType,
    NotificationRead,
    UnreadCountRead,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])
router.include_router(calls.router)

StaffUser = Annotated[AuthenticatedUser, Depends(require_roles(*STAFF_ROLES))]


@router.get("", response_model=Page[NotificationRead])
def list_my_notifications(
    db: DatabaseSession,
    actor: CurrentUser,
    pagination: Annotated[Pagination, Depends()],
    unread_only: bool = Query(default=False),
    event_type: NotificationEventType | None = None,
) -> Page[NotificationRead]:
    """Return paginated in-app notifications for the authenticated user."""
    return service.list_user_notifications(
        db,
        actor.user_id,
        pagination,
        unread_only=unread_only,
        event_type=event_type,
    )


@router.get("/unread-count", response_model=UnreadCountRead)
def get_my_unread_count(
    db: DatabaseSession,
    actor: CurrentUser,
) -> UnreadCountRead:
    """Return unread notification count for header badges."""
    return UnreadCountRead(unread_count=service.get_unread_count(db, actor.user_id))


@router.patch("/{notification_id}/read", response_model=NotificationRead)
def mark_one_notification_read(
    notification_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
) -> NotificationRead:
    """Mark one notification as read for its recipient."""
    return service.mark_notification_read(db, notification_id, actor.user_id)


@router.post("/read-all", response_model=dict[str, int])
def mark_all_notifications_read(
    db: DatabaseSession,
    actor: CurrentUser,
) -> dict[str, int]:
    """Mark all unread notifications for the authenticated user as read."""
    updated = service.mark_all_read(db, actor.user_id)
    return {"marked_read": updated}


@router.post("/events", response_model=NotificationEmitResponse, status_code=status.HTTP_201_CREATED)
def emit_notification_event(
    payload: NotificationCreate,
    db: DatabaseSession,
    actor: StaffUser,
) -> NotificationEmitResponse:
    """Emit an idempotent domain notification or reminder with optional external channel dispatch."""
    assert_student_self_or_staff(actor, payload.recipient_user_id)
    return service.emit_notification(db, payload, created_by=actor.user_id)


@router.get("/adapters", response_model=list[AdapterStatusRead])
def list_notification_adapters(
    _actor: StaffUser,
) -> list[AdapterStatusRead]:
    """Inspect configured optional external adapters (email, SMS, WhatsApp)."""
    return service.list_adapter_statuses()
