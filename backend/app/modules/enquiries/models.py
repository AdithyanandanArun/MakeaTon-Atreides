"""Persist walk-in, phone and other enquiries through their conversion."""

from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Enquiry(Base):
    """One prospective student lead, including its callback and conversion."""

    __tablename__ = "enquiries"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'closed', 'converted')", name="valid_status"),
        CheckConstraint(
            "source IN ('walk_in', 'phone', 'website', 'referral', 'social_media', 'other')",
            name="valid_source",
        ),
        CheckConstraint(
            "converted_kind IS NULL OR converted_kind IN ('trial', 'enrolment')",
            name="valid_conversion_kind",
        ),
        Index("ix_enquiries_status_follow_up_at", "status", "follow_up_at"),
        Index("ix_enquiries_source_status", "source", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320))
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    source_detail: Mapped[str | None] = mapped_column(String(160))
    notes: Mapped[str | None] = mapped_column(Text)
    follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open", server_default="open")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id"))
    converted_student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id"))
    converted_kind: Mapped[str | None] = mapped_column(String(16))
    converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now, server_default=func.now()
    )
