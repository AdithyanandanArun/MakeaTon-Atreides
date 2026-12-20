"""Store auditable invoices, payments, credit lots, reservations and adjustments."""
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint, func, text, true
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
    CheckConstraint("tax_amount >= 0", name="invoice_nonnegative_tax"),
    Index("ix_billing_invoice_student_created", "student_id", "created_at"),
    Index(
        "uq_billing_invoices_enrolment_category",
        "enrolment_id",
        "category",
        unique=True,
    ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_number: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    student_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="RESTRICT"), nullable=False)
    enrolment_id: Mapped[int | None] = mapped_column(
        ForeignKey("course_enrolments.id", ondelete="SET NULL")
    )
    registration_id: Mapped[int | None] = mapped_column(ForeignKey("registrations.id"), unique=True)
    course_name: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(24), nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    supplier_name: Mapped[str] = mapped_column(String(160), nullable=False, default="FirstGear Driving School")
    supplier_gstin: Mapped[str | None] = mapped_column(String(15))
    supplier_state_code: Mapped[str | None] = mapped_column(String(2))
    supplier_address: Mapped[str | None] = mapped_column(String(500))
    place_of_supply_state_code: Mapped[str | None] = mapped_column(String(2))
    payer_name: Mapped[str | None] = mapped_column(String(160))
    payer_gstin: Mapped[str | None] = mapped_column(String(15))
    payer_id: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id", ondelete="SET NULL"))
    source: Mapped[str] = mapped_column(String(80), nullable=False, default="unspecified")
    total_lessons: Mapped[int] = mapped_column(Integer, nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    credit_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="unpaid")
    payment_plan: Mapped[str] = mapped_column(String(24), nullable=False, default="full", server_default="full")
    credit_release: Mapped[str] = mapped_column(String(24), nullable=False, default="proportional", server_default="proportional")
    plan_approved_by_id: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id", ondelete="SET NULL"))
    credits_issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Payment(Base):
    """Append-only cash/UPI receipts and refund audit records."""

    __tablename__ = "billing_payments"
    __table_args__ = (
        CheckConstraint("kind IN ('payment', 'refund')", name="payment_kind"),
        CheckConstraint("method IN ('cash', 'card', 'upi')", name="payment_method"),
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
        CheckConstraint("event_type IN ('purchase', 'reserve', 'complete', 'no_show', 'cancel_release', 'late_cancel', 'expired_release', 'adjustment', 'refund_reversal')", name="credit_ledger_event_type"),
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


class InvoiceLine(Base):
    """Immutable item and tax snapshot for a printable invoice."""

    __tablename__ = "billing_invoice_lines"
    __table_args__ = (
        CheckConstraint("kind IN ('school_fee', 'government_fee', 'other')", name="invoice_line_kind"),
        CheckConstraint("tax_treatment IN ('taxable', 'exempt', 'zero_rated', 'non_gst')", name="invoice_line_tax_treatment"),
        CheckConstraint("quantity > 0 AND unit_amount >= 0", name="invoice_line_valid_quantity_amount"),
        CheckConstraint("tax_rate >= 0 AND tax_rate <= 100", name="invoice_line_valid_tax_rate"),
        CheckConstraint("base_amount >= 0 AND tax_amount >= 0 AND total_amount >= 0", name="invoice_line_nonnegative_amounts"),
        Index("ix_billing_invoice_lines_invoice", "invoice_id", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("billing_invoices.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("1.00"))
    unit_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    tax_treatment: Mapped[str] = mapped_column(String(16), nullable=False, default="non_gst")
    tax_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=Decimal("0.00"))
    base_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    tax_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)


class BillingSettings(Base):
    """School GST/supplier identity used as the default for new invoices."""

    __tablename__ = "billing_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    supplier_name: Mapped[str] = mapped_column(String(160), nullable=False, default="FirstGear Driving School")
    supplier_gstin: Mapped[str | None] = mapped_column(String(15))
    instalments_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    instalment_credit_release: Mapped[str] = mapped_column(String(24), nullable=False, default="proportional", server_default="proportional")
    extra_lesson_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, default=Decimal("450.00"), server_default="450.00")
    state_code: Mapped[str | None] = mapped_column(String(2))
    address: Mapped[str | None] = mapped_column(String(500))
    updated_by_id: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class PaymentAllocation(Base):
    """Allocation audit row; the current collection flow allocates one payment to one invoice."""

    __tablename__ = "billing_payment_allocations"
    __table_args__ = (
        CheckConstraint("amount > 0", name="payment_allocation_positive_amount"),
        UniqueConstraint("payment_id", "invoice_id", name="uq_billing_payment_allocation_payment_invoice"),
        Index("ix_billing_payment_allocations_invoice", "invoice_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    payment_id: Mapped[int] = mapped_column(ForeignKey("billing_payments.id", ondelete="RESTRICT"), nullable=False)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("billing_invoices.id", ondelete="RESTRICT"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class InvoiceAdjustment(Base):
    """Append-only, idempotent changes to the amount due on an invoice."""

    __tablename__ = "billing_invoice_adjustments"
    __table_args__ = (
        CheckConstraint("amount_delta <> 0", name="invoice_adjustment_nonzero"),
        UniqueConstraint("idempotency_key", name="uq_billing_invoice_adjustment_idempotency"),
        Index("ix_billing_invoice_adjustments_invoice", "invoice_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("billing_invoices.id", ondelete="RESTRICT"), nullable=False)
    amount_delta: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class InstructorRate(Base):
    """Effective-dated hourly instructor compensation terms."""

    __tablename__ = "payroll_instructor_rates"
    __table_args__ = (
        CheckConstraint("hourly_rate > 0", name="instructor_rate_positive"),
        UniqueConstraint("instructor_id", "effective_from", name="uq_payroll_instructor_rate_start"),
        Index("ix_payroll_instructor_rates_period", "instructor_id", "effective_from", "effective_to"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    instructor_id: Mapped[int] = mapped_column(ForeignKey("instructors.id", ondelete="RESTRICT"), nullable=False)
    hourly_rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class TeachingRecord(Base):
    """Actual delivered lesson duration, separate from scheduled slot length."""

    __tablename__ = "payroll_teaching_records"
    __table_args__ = (
        CheckConstraint("actual_minutes > 0", name="teaching_record_positive_minutes"),
        UniqueConstraint("booking_id", name="uq_payroll_teaching_booking"),
        Index("ix_payroll_teaching_record_instructor", "instructor_id", "taught_at"),
        # A shared session (same coach and slot) is paid once, on its first payable record.
        Index("uq_payroll_teaching_session_payable", "session_key", unique=True,
              sqlite_where=text("payable"), postgresql_where=text("payable")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="RESTRICT"), nullable=False)
    instructor_id: Mapped[int] = mapped_column(ForeignKey("instructors.id", ondelete="RESTRICT"), nullable=False)
    actual_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    taught_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recorded_by_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    session_key: Mapped[str] = mapped_column(String(80), nullable=False, default="", server_default="")
    payable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=true())
    approved_by_id: Mapped[int | None] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PayrollRun(Base):
    """A generated, reproducible payroll period with frozen lesson rates."""

    __tablename__ = "payroll_runs"
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="payroll_run_valid_period"),
        CheckConstraint("status IN ('draft', 'partial', 'paid')", name="payroll_run_status"),
        UniqueConstraint("idempotency_key", name="uq_payroll_run_idempotency"),
        Index("ix_payroll_runs_period", "start_at", "end_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="draft")
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PayrollLine(Base):
    """Frozen delivered duration and hourly-rate calculation for one lesson."""

    __tablename__ = "payroll_lines"
    __table_args__ = (
        CheckConstraint("actual_minutes > 0 AND hourly_rate > 0 AND amount > 0", name="payroll_line_positive_values"),
        UniqueConstraint("teaching_record_id", name="uq_payroll_line_teaching_record"),
        Index("ix_payroll_lines_instructor", "run_id", "instructor_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("payroll_runs.id", ondelete="CASCADE"), nullable=False)
    teaching_record_id: Mapped[int] = mapped_column(ForeignKey("payroll_teaching_records.id", ondelete="RESTRICT"), nullable=False)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="RESTRICT"), nullable=False)
    instructor_id: Mapped[int] = mapped_column(ForeignKey("instructors.id", ondelete="RESTRICT"), nullable=False)
    actual_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    hourly_rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)


class PayrollAdjustment(Base):
    """Audited payroll additions/corrections, idempotent across retries."""

    __tablename__ = "payroll_adjustments"
    __table_args__ = (
        CheckConstraint("amount_delta <> 0", name="payroll_adjustment_nonzero"),
        UniqueConstraint("idempotency_key", name="uq_payroll_adjustment_idempotency"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("payroll_runs.id", ondelete="RESTRICT"), nullable=False)
    instructor_id: Mapped[int | None] = mapped_column(ForeignKey("instructors.id", ondelete="RESTRICT"))
    amount_delta: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    created_by_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PayrollPayment(Base):
    """Append-only payroll disbursement record; supports partial payouts."""

    __tablename__ = "payroll_payments"
    __table_args__ = (
        CheckConstraint("amount > 0", name="payroll_payment_positive_amount"),
        CheckConstraint("method IN ('cash', 'card', 'upi', 'bank_transfer')", name="payroll_payment_method"),
        UniqueConstraint("idempotency_key", name="uq_payroll_payment_idempotency"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("payroll_runs.id", ondelete="RESTRICT"), nullable=False)
    instructor_id: Mapped[int] = mapped_column(ForeignKey("instructors.id", ondelete="RESTRICT"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    method: Mapped[str] = mapped_column(String(16), nullable=False)
    reference: Mapped[str | None] = mapped_column(String(160))
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    recorded_by_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False)


class CheckoutOrder(Base):
    __tablename__ = "billing_checkout_orders"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("billing_invoices.id"), nullable=False, index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("operations_accounts.id"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    provider_order_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    provider_payment_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="creating")
    payment_id: Mapped[int | None] = mapped_column(ForeignKey("billing_payments.id"))
