"""Store auditable invoices, payments, credit lots, reservations and adjustments."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CreditAccount(Base):
    """Lockable per-student/category row used to serialize credit spending."""

    __tablename__ = "billing_credit_accounts"
    __table_args__ = (
        UniqueConstraint("student_id", "category", name="uq_billing_credit_account_student_category"),
        CheckConstraint("category IN ('two_wheeler', 'four_wheeler')", name="credit_account_category"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="CASCADE"), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CreditLot(Base):
    """Credits originating from one package or authorized adjustment."""

    __tablename__ = "billing_credit_lots"
    __table_args__ = (
        CheckConstraint("category IN ('two_wheeler', 'four_wheeler')", name="credit_lot_category"),
        CheckConstraint("original_credits > 0", name="credit_lot_positive_original"),
        CheckConstraint("available_credits >= 0 AND reserved_credits >= 0 AND used_credits >= 0", name="credit_lot_nonnegative"),
        CheckConstraint("available_credits + reserved_credits + used_credits <= original_credits", name="credit_lot_credit_conservation"),
        Index("ix_billing_credit_lot_account_expiry", "account_id", "expires_at"),
        Index("ix_billing_credit_lot_student_category_expiry", "student_id", "category", "expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("billing_credit_accounts.id", ondelete="CASCADE"), nullable=False)
    student_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="CASCADE"), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("billing_invoices.id", ondelete="SET NULL"))
    original_credits: Mapped[int] = mapped_column(Integer, nullable=False)
    available_credits: Mapped[int] = mapped_column(Integer, nullable=False)
    reserved_credits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_credits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Invoice(Base):
    """Snapshot a course package fee and track payments independently."""

    __tablename__ = "billing_invoices"
    __table_args__ = (
        CheckConstraint("category IN ('two_wheeler', 'four_wheeler')", name="invoice_category"),
        CheckConstraint("subtotal >= 0 AND discount_amount >= 0 AND total_amount >= 0", name="invoice_nonnegative_amounts"),
        CheckConstraint("total_lessons >= 0", name="invoice_nonnegative_lessons"),
        Index("ix_billing_invoice_student_created", "student_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    student_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="RESTRICT"), nullable=False)
    course_name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    total_lessons: Mapped[int] = mapped_column(Integer, nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    credit_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="unpaid")
    credits_issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Payment(Base):
    """Append-only cash/UPI receipts and refund audit records."""

    __tablename__ = "billing_payments"
    __table_args__ = (
        CheckConstraint("kind IN ('payment', 'refund')", name="payment_kind"),
        CheckConstraint("method IN ('cash', 'upi')", name="payment_method"),
        CheckConstraint("amount > 0", name="payment_positive_amount"),
        Index("ix_billing_payment_student_paid", "student_id", "paid_at"),
        Index("ix_billing_payment_invoice_kind", "invoice_id", "kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    receipt_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("billing_invoices.id", ondelete="RESTRICT"), nullable=False)
    student_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    kind: Mapped[str] = mapped_column(String(12), nullable=False, default="payment")
    method: Mapped[str] = mapped_column(String(12), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    reference: Mapped[str | None] = mapped_column(String(160))
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    recorded_by_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)


class CreditLedger(Base):
    """Immutable deltas describing every credit grant, reservation and use."""

    __tablename__ = "billing_credit_ledger"
    __table_args__ = (
        CheckConstraint("event_type IN ('purchase', 'reserve', 'complete', 'no_show', 'cancel_release', 'expired_release', 'adjustment', 'refund_reversal')", name="credit_ledger_event_type"),
        CheckConstraint("category IN ('two_wheeler', 'four_wheeler')", name="credit_ledger_category"),
        UniqueConstraint("booking_id", "event_type", name="uq_billing_credit_ledger_booking_event"),
        Index("ix_billing_credit_ledger_student_created", "student_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    event_type: Mapped[str] = mapped_column(String(24), nullable=False)
    credit_lot_id: Mapped[int | None] = mapped_column(ForeignKey("billing_credit_lots.id", ondelete="RESTRICT"))
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("billing_invoices.id", ondelete="SET NULL"))
    booking_id: Mapped[int | None] = mapped_column(ForeignKey("bookings.id", ondelete="SET NULL"))
    available_delta: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reserved_delta: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_delta: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    amount_delta: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True)
    note: Mapped[str | None] = mapped_column(String(500))
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
