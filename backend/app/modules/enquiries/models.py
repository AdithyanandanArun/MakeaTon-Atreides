"""Persist walk-in, phone and other enquiries through their conversion."""

from datetime import datetime, timezone

from sqlalchemy import (
    JSON, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, event, func, inspect,
)
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db.base import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Enquiry(Base):
    """One prospective student lead, including its qualification, callback and conversion."""

    __tablename__ = "enquiries"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'closed', 'converted')", name="valid_status"),
        CheckConstraint(
            "source IN ('walk_in', 'phone', 'website', 'referral', 'social_media', 'other', 'whatsapp', 'parent')",
            name="valid_source",
        ),
        CheckConstraint(
            "converted_kind IS NULL OR converted_kind IN ('trial', 'enrolment')",
            name="valid_conversion_kind",
        ),
        CheckConstraint(
            "vehicle_preference IS NULL OR vehicle_preference IN ('two_wheeler', 'four_wheeler', 'both', 'undecided')",
            name="valid_vehicle_preference",
        ),
        CheckConstraint(
            "licence_status IS NULL OR licence_status IN ('none', 'learner', 'driving', 'unknown')",
            name="valid_licence_status",
        ),
        Index("ix_enquiries_status_follow_up_at", "status", "follow_up_at"),
        Index("ix_enquiries_source_status", "source", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    # Digits of `phone`, kept in step by the listeners below, so lookups ignore spaces, dashes and "+".
    phone_digits: Mapped[str] = mapped_column(String(32), nullable=False, default="", server_default="", index=True)
    email: Mapped[str | None] = mapped_column(String(320))
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    source_detail: Mapped[str | None] = mapped_column(String(160))
    vehicle_preference: Mapped[str | None] = mapped_column(String(16))
    licence_status: Mapped[str | None] = mapped_column(String(16))
    timing_preference: Mapped[str | None] = mapped_column(String(160))
    pickup_preference: Mapped[str | None] = mapped_column(String(240))
    notes: Mapped[str | None] = mapped_column(Text)
    follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open", server_default="open")
    closed_reason: Mapped[str | None] = mapped_column(String(500))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    assigned_to_id: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id"))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id"))
    converted_student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id"))
    converted_kind: Mapped[str | None] = mapped_column(String(16))
    converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trial_converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now, server_default=func.now()
    )


EVENT_KINDS = ("created", "contact", "import", "updated", "closed", "reopened", "converted")
CONTACT_CHANNELS = ("call", "whatsapp", "sms", "email", "walk_in", "other")


class EnquiryEvent(Base):
    """One entry in an enquiry's history: creation, logged contact, provider import, edit or status change."""

    __tablename__ = "enquiry_events"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('created', 'contact', 'import', 'updated', 'closed', 'reopened', 'converted')",
            name="valid_kind",
        ),
        CheckConstraint(
            "channel IS NULL OR channel IN ('call', 'whatsapp', 'sms', 'email', 'walk_in', 'other')",
            name="valid_channel",
        ),
        CheckConstraint("direction IS NULL OR direction IN ('inbound', 'outbound')", name="valid_direction"),
        Index("ix_enquiry_events_enquiry_id_occurred_at", "enquiry_id", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enquiry_id: Mapped[int] = mapped_column(ForeignKey("enquiries.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    channel: Mapped[str | None] = mapped_column(String(16))
    direction: Mapped[str | None] = mapped_column(String(8))
    outcome: Mapped[str | None] = mapped_column(String(24))
    summary: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(String(32))
    external_id: Mapped[str | None] = mapped_column(String(160))
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id"))
    details: Mapped[dict | None] = mapped_column(JSON)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


class EnquiryExternalRef(Base):
    """A provider's own identifier for an imported lead; the unique key makes re-imports harmless."""

    __tablename__ = "enquiry_external_refs"
    __table_args__ = (UniqueConstraint("provider", "external_id", name="uq_enquiry_external_refs_provider_external_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(160), nullable=False)
    enquiry_id: Mapped[int] = mapped_column(ForeignKey("enquiries.id"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )


def digits_of(value: str | None) -> str:
    return "".join(character for character in value or "" if character.isdecimal())


@event.listens_for(Enquiry, "before_insert")
@event.listens_for(Enquiry, "before_update")
def _sync_phone_digits(_mapper, _connection, target: Enquiry) -> None:
    target.phone_digits = digits_of(target.phone)


@event.listens_for(Session, "before_flush")
def _record_status_changes(session: Session, _flush_context, _instances) -> None:
    """Log closes, reopenings and conversions however they happen (API, admission or trial approval)."""
    for target in list(session.dirty):
        if not isinstance(target, Enquiry):
            continue
        state = inspect(target)
        status, kind = state.attrs.status.history, state.attrs.converted_kind.history
        if status.has_changes() and status.deleted:
            previous = status.deleted[0]
        else:
            previous = None
        if target.status == "converted" and (previous not in (None, "converted") or kind.has_changes()):
            session.add(EnquiryEvent(
                enquiry_id=target.id, kind="converted",
                summary=f"Converted to {target.converted_kind}.",
                details={"converted_kind": target.converted_kind, "student_id": target.converted_student_id},
            ))
        elif previous is not None and target.status in {"closed", "open"}:
            session.add(EnquiryEvent(
                enquiry_id=target.id, kind="closed" if target.status == "closed" else "reopened",
                summary=target.closed_reason if target.status == "closed" else None,
                details={"from": previous},
            ))
