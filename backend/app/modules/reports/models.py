"""Persist manager-entered operating expenses for reconciled reporting."""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Expense(Base):
    """An auditable business expense, dated when it was incurred."""

    __tablename__ = "report_expenses"
    __table_args__ = (
        CheckConstraint("amount > 0", name="positive_amount"),
        Index("ix_report_expenses_incurred_at", "incurred_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    incurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_by_id: Mapped[int] = mapped_column(
        ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class StaffRate(Base):
    """Effective-dated hourly pay for non-instructor staff (history is never overwritten)."""

    __tablename__ = "payroll_staff_rates"
    __table_args__ = (
        CheckConstraint("hourly_rate > 0", name="staff_rate_positive"),
        UniqueConstraint("staff_id", "effective_from", name="uq_payroll_staff_rate_start"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    hourly_rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class StaffPayout(Base):
    """One idempotent disbursement covering a set of approved time entries."""

    __tablename__ = "payroll_staff_payouts"
    __table_args__ = (
        CheckConstraint("amount > 0 AND minutes > 0", name="staff_payout_positive"),
        CheckConstraint("method IN ('cash', 'card', 'upi', 'bank_transfer')", name="staff_payout_method"),
        UniqueConstraint("idempotency_key", name="uq_payroll_staff_payout_idempotency"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(160))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    paid_by_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class StaffTimeEntry(Base):
    """An explicit punch pair; pay only follows manager approval."""

    __tablename__ = "payroll_staff_time_entries"
    __table_args__ = (
        CheckConstraint("punch_out_at IS NULL OR punch_out_at > punch_in_at", name="staff_time_valid_range"),
        CheckConstraint("status IN ('open', 'pending', 'approved', 'rejected')", name="staff_time_status"),
        # One open punch per person: a double punch-in race loses at the database.
        Index("uq_payroll_staff_one_open", "staff_id", unique=True,
              sqlite_where=text("punch_out_at IS NULL"), postgresql_where=text("punch_out_at IS NULL")),
        Index("ix_payroll_staff_time_lookup", "staff_id", "punch_in_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    punch_in_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    punch_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="open")
    original_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    original_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    correction_reason: Mapped[str | None] = mapped_column(String(500))
    corrected_by_id: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"))
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(String(500))
    payout_id: Mapped[int | None] = mapped_column(ForeignKey("payroll_staff_payouts.id", ondelete="RESTRICT"))
    paid_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    paid_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
