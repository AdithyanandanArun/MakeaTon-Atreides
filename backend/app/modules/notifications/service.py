"""Stage rollback-safe notifications, prevent duplicates and dispatch optional adapters after commit."""
from __future__ import annotations

from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import and_, event, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.contracts import Page
from app.core.pagination import Pagination
from app.integrations.notifications import (
    DeliveryMessage,
    NotificationAdapterRegistry,
    adapter_registry,
)
from app.modules.notifications.models import Notification, NotificationDelivery
from app.modules.notifications.schemas import (
    AdapterStatusRead,
    ExternalChannel,
    NotificationCreate,
    NotificationEmitResponse,
    NotificationEventType,
    NotificationRead,
)

_PENDING_DISPATCH_KEY = "_firstgear_pending_notifications"
_HOOKS_ATTACHED_KEY = "_firstgear_notification_hooks_attached"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _attach_session_hooks(db: Session) -> None:
    """Attach post-commit dispatch and post-rollback discard hooks once per SQLAlchemy Session."""
    if db.info.get(_HOOKS_ATTACHED_KEY):
        return
    db.info[_HOOKS_ATTACHED_KEY] = True

    @event.listens_for(db, "after_commit")
    def _on_after_commit(session: Session) -> None:
        pending: list[dict[str, object]] = session.info.pop(_PENDING_DISPATCH_KEY, [])
        if not pending:
            return
        bind = session.get_bind()
        for item in pending:
            channels: list[str] = item["channels"]  # type: ignore[assignment]
            registry: NotificationAdapterRegistry = item["registry"]  # type: ignore[assignment]
            if not channels:
                continue
            results = registry.dispatch(
                channels,
                lambda ch, it=item: DeliveryMessage(
                    notification_id=str(it["notification_id"]),
                    recipient_user_id=str(it["recipient_user_id"]),
                    channel=ch,
                    event_type=str(it["event_type"]),
                    title=str(it["title"]),
                    body=str(it["body"]),
                    payload=dict(it["payload"]),  # type: ignore[arg-type]
                ),
            )
            if bind is not None and results:
                with Session(bind=bind, expire_on_commit=False) as log_session:
                    for res in results:
                        log_session.add(
                            NotificationDelivery(
                                notification_id=str(item["notification_id"]),
                                channel=res.channel,
                                provider=res.provider,
                                status=res.status,
                                detail=res.detail,
                            )
                        )
                    log_session.commit()

    @event.listens_for(db, "after_rollback")
    def _on_after_rollback(session: Session) -> None:
        # Discard all staged external dispatches when the business transaction rolls back.
        session.info.pop(_PENDING_DISPATCH_KEY, None)


def stage_notification(
    db: Session,
    payload: NotificationCreate,
    *,
    created_by: str | None = None,
    registry: NotificationAdapterRegistry | None = None,
) -> tuple[Notification, bool]:
    """Stage an in-app notification inside the caller's transaction without committing.

    Returns ``(notification, deduplicated)``.
    - If ``dedupe_key`` already exists, returns the existing row with ``deduplicated=True``
      and does NOT queue any external adapter dispatch.
    - If the caller rolls back the transaction, both the DB row and any queued external
      adapter calls are discarded cleanly.
    """
    _attach_session_hooks(db)
    dedupe_key = payload.dedupe_key.strip() if payload.dedupe_key else None

    if dedupe_key:
        existing = db.scalar(
            select(Notification)
            .options(selectinload(Notification.deliveries))
            .where(Notification.dedupe_key == dedupe_key)
        )
        if existing is not None:
            return existing, True

    notification = Notification(
        recipient_user_id=payload.recipient_user_id.strip(),
        event_type=payload.event_type.value,
        title=payload.title.strip(),
        body=payload.body.strip(),
        payload=dict(payload.payload),
        dedupe_key=dedupe_key,
        created_by=created_by,
    )

    dialect_name = db.get_bind().dialect.name if db.get_bind() is not None else ""
    try:
        if dedupe_key and dialect_name == "postgresql":
            with db.begin_nested():
                db.add(notification)
                db.flush()
        else:
            db.add(notification)
            db.flush()
    except IntegrityError:
        if dedupe_key:
            if dialect_name != "postgresql":
                db.rollback()
            existing = db.scalar(
                select(Notification)
                .options(selectinload(Notification.deliveries))
                .where(Notification.dedupe_key == dedupe_key)
            )
            if existing is not None:
                return existing, True
        raise

    unique_channels = list(dict.fromkeys(ch.value for ch in payload.channels))
    if unique_channels:
        queue = db.info.setdefault(_PENDING_DISPATCH_KEY, [])
        queue.append(
            {
                "notification_id": notification.id,
                "recipient_user_id": notification.recipient_user_id,
                "event_type": notification.event_type,
                "title": notification.title,
                "body": notification.body,
                "payload": dict(notification.payload),
                "channels": unique_channels,
                "registry": registry or adapter_registry,
            }
        )

    return notification, False


def emit_notification(
    db: Session,
    payload: NotificationCreate,
    *,
    created_by: str | None = None,
    registry: NotificationAdapterRegistry | None = None,
) -> NotificationEmitResponse:
    """Persist a notification, commit the transaction and return post-commit delivery logs."""
    notification, deduplicated = stage_notification(
        db, payload, created_by=created_by, registry=registry
    )
    if not deduplicated:
        db.commit()

    loaded = db.scalar(
        select(Notification)
        .options(selectinload(Notification.deliveries))
        .where(Notification.id == notification.id)
    )
    assert loaded is not None
    return NotificationEmitResponse(
        notification=NotificationRead.model_validate(loaded),
        deduplicated=deduplicated,
    )


def list_user_notifications(
    db: Session,
    recipient_user_id: str,
    pagination: Pagination,
    *,
    unread_only: bool = False,
    event_type: NotificationEventType | None = None,
) -> Page[NotificationRead]:
    conditions = [Notification.recipient_user_id == recipient_user_id]
    if unread_only:
        conditions.append(Notification.is_read.is_(False))
    if event_type is not None:
        conditions.append(Notification.event_type == event_type.value)

    where_clause = and_(*conditions)
    total = db.scalar(select(func.count()).select_from(Notification).where(where_clause)) or 0
    rows = db.scalars(
        select(Notification)
        .options(selectinload(Notification.deliveries))
        .where(where_clause)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .offset(pagination.offset)
        .limit(pagination.page_size)
    ).all()
    return Page(
        items=[NotificationRead.model_validate(r) for r in rows],
        page=pagination.page,
        page_size=pagination.page_size,
        total=int(total),
    )


def get_unread_count(db: Session, recipient_user_id: str) -> int:
    count = db.scalar(
        select(func.count())
        .select_from(Notification)
        .where(
            Notification.recipient_user_id == recipient_user_id,
            Notification.is_read.is_(False),
        )
    )
    return int(count or 0)


def mark_notification_read(
    db: Session, notification_id: str, recipient_user_id: str
) -> NotificationRead:
    notification = db.scalar(
        select(Notification)
        .options(selectinload(Notification.deliveries))
        .where(Notification.id == notification_id)
    )
    if notification is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")
    if notification.recipient_user_id != recipient_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You may only modify your own notifications.",
        )

    if not notification.is_read:
        notification.is_read = True
        notification.read_at = _utcnow()
        db.commit()
        db.refresh(notification)
    return NotificationRead.model_validate(notification)


def mark_all_read(db: Session, recipient_user_id: str) -> int:
    now = _utcnow()
    result = db.execute(
        update(Notification)
        .where(
            Notification.recipient_user_id == recipient_user_id,
            Notification.is_read.is_(False),
        )
        .values(is_read=True, read_at=now)
    )
    db.commit()
    return int(result.rowcount or 0)


def list_adapter_statuses(
    registry: NotificationAdapterRegistry | None = None,
) -> list[AdapterStatusRead]:
    reg = registry or adapter_registry
    return [AdapterStatusRead(**item) for item in reg.describe_all()]


def notify_student(db: Session, student_id: int | str, event_type: str, title: str, body: str) -> None:
    """Commit a student's inbox update together with the originating change."""
    stage_notification(db, NotificationCreate(
        recipient_user_id=str(student_id), event_type=event_type, title=title, body=body,
    ))
