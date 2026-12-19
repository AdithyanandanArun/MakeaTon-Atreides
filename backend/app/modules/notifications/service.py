"""Stage rollback-safe notifications, prevent duplicates and dispatch optional adapters after commit."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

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
from app.modules.notifications.models import (
    Notification,
    NotificationDelivery,
    Preference,
)
from app.modules.notifications.schemas import (
    AdapterStatusRead,
    NotificationCreate,
    NotificationEmitResponse,
    NotificationEventType,
    NotificationRead,
)

_PENDING_DISPATCH_KEY = "_firstgear_pending_notifications"
_HOOKS_ATTACHED_KEY = "_firstgear_notification_hooks_attached"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _consented(db, recipient):
    if not recipient.isdecimal() or int(recipient) > 2147483647:
        return False
    pref = db.get(Preference, int(recipient))
    return bool(pref and pref.whatsapp)


# Events worth a WhatsApp message to a learner who opted in; other events stay in-app only.
WHATSAPP_EVENTS = frozenset({
    "lesson_booking", "lesson_cancellation", "lesson_reminder", "lesson_rescheduled",
    "instructor_reassignment", "test_appointment", "payment_reminder", "callback", "document_review",
})


def _whatsapp_number(db, recipient):
    """Learners' numbers live on their student record (same ID as the operations account)."""
    from app.integrations.whatsapp import normalize_number
    from app.modules.students.models import Student

    if not recipient.isdecimal() or int(recipient) > 2147483647:
        return None
    phone = db.scalar(select(Student.phone).where(Student.id == int(recipient)))
    return normalize_number(phone)


def dispatch_pending(db: Session, registry=adapter_registry, *, now=None, ids=None, limit=25):
    """Claim a bounded batch. Real gateways must dedupe by notification ID and channel."""
    now = now or _utcnow()
    query = select(NotificationDelivery).where(NotificationDelivery.next_attempt_at <= now)
    if ids is not None:
        query = query.where(NotificationDelivery.id.in_(ids))
    deliveries = db.scalars(query.order_by(NotificationDelivery.next_attempt_at)
                            .limit(limit).with_for_update(skip_locked=True)).all()
    for row in deliveries:
        note = row.notification
        row.attempts += 1
        row.attempted_at = now
        row.next_attempt_at = None
        destination = _whatsapp_number(db, note.recipient_user_id) if row.channel == "whatsapp" else None
        if row.channel == "whatsapp" and not _consented(db, note.recipient_user_id):
            row.status, row.detail = "skipped", "WhatsApp consent not granted."
        else:
            result, = registry.dispatch([row.channel], lambda channel, note=note: DeliveryMessage(
                notification_id=note.id, recipient_user_id=note.recipient_user_id,
                channel=channel, event_type=note.event_type, title=note.title,
                body=note.body, payload=note.payload, to=destination,
            ))
            row.provider, row.status = result.provider, result.status
            row.detail = "Delivery failed." if result.status == "failed" else result.detail
            if row.status == "failed" and row.attempts < 5:
                row.next_attempt_at = now + timedelta(minutes=2 ** (row.attempts - 1))
        row.history = [*row.history, {"at": now.isoformat(), "status": row.status, "provider": row.provider}]
    return len(deliveries)


def _attach_session_hooks(db: Session) -> None:
    """Explicitly supplied in-process registries can run after commit; production uses the worker."""
    if db.info.get(_HOOKS_ATTACHED_KEY):
        return
    db.info[_HOOKS_ATTACHED_KEY] = True

    @event.listens_for(db, "after_commit")
    def _on_after_commit(session: Session) -> None:
        if session.in_nested_transaction():
            return
        for registry, ids in session.info.pop(_PENDING_DISPATCH_KEY, []):
            with Session(bind=session.get_bind()) as delivery_session:
                dispatch_pending(delivery_session, registry, ids=ids)
                delivery_session.commit()

    @event.listens_for(db, "after_rollback")
    def _on_after_rollback(session: Session) -> None:
        if not session.in_nested_transaction():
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
    dedupe_key = payload.dedupe_key.strip() if payload.dedupe_key else None

    if dedupe_key:
        existing = db.scalar(
            select(Notification)
            .options(selectinload(Notification.deliveries))
            .where(Notification.dedupe_key == dedupe_key)
        )
        if existing is not None:
            if existing.recipient_user_id != payload.recipient_user_id.strip():
                raise HTTPException(409, "This event key is already in use.")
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
                if existing.recipient_user_id != payload.recipient_user_id.strip():
                    raise HTTPException(409, "This event key is already in use.")
                return existing, True
        raise

    channels = [ch.value for ch in payload.channels]
    whatsapp = (registry or adapter_registry).get("whatsapp")
    if (not channels and whatsapp is not None and whatsapp.is_enabled
            and notification.event_type in WHATSAPP_EVENTS and _consented(db, notification.recipient_user_id)):
        channels.append("whatsapp")
    deliveries = []
    for channel in dict.fromkeys(channels):
        adapter = (registry or adapter_registry).get(channel)
        enabled = adapter and adapter.is_enabled
        reason = None if enabled else "Adapter disabled."
        if channel == "whatsapp" and not _consented(db, notification.recipient_user_id):
            reason = "WhatsApp consent not granted."
        row = NotificationDelivery(
            notification_id=notification.id, channel=channel,
            provider=adapter.provider_name if adapter else "unknown",
            status="skipped" if reason else "pending", detail=reason,
            next_attempt_at=None if reason else _utcnow(),
        )
        db.add(row)
        deliveries.append(row)
    if deliveries:
        db.flush()
        if registry is not None:
            _attach_session_hooks(db)
            db.info.setdefault(_PENDING_DISPATCH_KEY, []).append((registry, [d.id for d in deliveries]))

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
