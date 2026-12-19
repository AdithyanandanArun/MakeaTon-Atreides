"""Add itemized GST billing, payroll history, and reconciliation ledgers."""
from alembic import op
import sqlalchemy as sa


revision = "v2_finance"
down_revision = "0007_booking_preferences"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("billing_invoices", sa.Column("tax_amount", sa.Numeric(12, 2), server_default="0.00", nullable=False))
    op.add_column("billing_invoices", sa.Column("supplier_name", sa.String(160), server_default="FirstGear Driving School", nullable=False))
    op.add_column("billing_invoices", sa.Column("supplier_gstin", sa.String(15), nullable=True))
    op.add_column("billing_invoices", sa.Column("supplier_state_code", sa.String(2), nullable=True))
    op.add_column("billing_invoices", sa.Column("supplier_address", sa.String(500), nullable=True))
    op.add_column("billing_invoices", sa.Column("place_of_supply_state_code", sa.String(2), nullable=True))
    op.add_column("billing_invoices", sa.Column("payer_name", sa.String(160), nullable=True))
    op.add_column("billing_invoices", sa.Column("payer_gstin", sa.String(15), nullable=True))
    op.add_column("billing_invoices", sa.Column("payer_id", sa.Integer(), nullable=True))
    op.add_column("billing_invoices", sa.Column("source", sa.String(80), server_default="unspecified", nullable=False))
    op.create_check_constraint(
        op.f("ck_billing_invoices_invoice_nonnegative_tax"), "billing_invoices", "tax_amount >= 0"
    )
    op.create_foreign_key(
        "fk_billing_invoices_payer_id_operations_accounts", "billing_invoices",
        "operations_accounts", ["payer_id"], ["id"], ondelete="SET NULL",
    )
    with op.batch_alter_table("billing_payments") as batch:
        batch.drop_constraint(op.f("ck_billing_payments_payment_method"), type_="check")
        batch.create_check_constraint(
            op.f("ck_billing_payments_payment_method"), "method IN ('cash', 'card', 'upi')"
        )

    op.create_table(
        "billing_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("supplier_name", sa.String(160), nullable=False),
        sa.Column("supplier_gstin", sa.String(15), nullable=True),
        sa.Column("state_code", sa.String(2), nullable=True),
        sa.Column("address", sa.String(500), nullable=True),
        sa.Column("updated_by_id", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["updated_by_id"], ["operations_accounts.id"], name=op.f("fk_billing_settings_updated_by_id_operations_accounts"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_billing_settings")),
    )
    op.create_table(
        "billing_invoice_lines",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("invoice_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("description", sa.String(240), nullable=False),
        sa.Column("quantity", sa.Numeric(10, 2), nullable=False),
        sa.Column("unit_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("tax_treatment", sa.String(16), nullable=False),
        sa.Column("tax_rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("base_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("tax_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("total_amount", sa.Numeric(12, 2), nullable=False),
        sa.CheckConstraint("kind IN ('school_fee', 'government_fee', 'other')", name=op.f("ck_billing_invoice_lines_invoice_line_kind")),
        sa.CheckConstraint("tax_treatment IN ('taxable', 'exempt', 'zero_rated', 'non_gst')", name=op.f("ck_billing_invoice_lines_invoice_line_tax_treatment")),
        sa.CheckConstraint("quantity > 0 AND unit_amount >= 0", name=op.f("ck_billing_invoice_lines_invoice_line_valid_quantity_amount")),
        sa.CheckConstraint("tax_rate >= 0 AND tax_rate <= 100", name=op.f("ck_billing_invoice_lines_invoice_line_valid_tax_rate")),
        sa.CheckConstraint("base_amount >= 0 AND tax_amount >= 0 AND total_amount >= 0", name=op.f("ck_billing_invoice_lines_invoice_line_nonnegative_amounts")),
        sa.ForeignKeyConstraint(["invoice_id"], ["billing_invoices.id"], name=op.f("fk_billing_invoice_lines_invoice_id_billing_invoices"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_billing_invoice_lines")),
    )
    op.create_index("ix_billing_invoice_lines_invoice", "billing_invoice_lines", ["invoice_id", "id"])
    op.execute(sa.text("""
        INSERT INTO billing_invoice_lines
            (invoice_id, kind, description, quantity, unit_amount, tax_treatment, tax_rate, base_amount, tax_amount, total_amount)
        SELECT id, 'school_fee', course_name, 1.00, subtotal, 'non_gst', 0.00,
               CASE WHEN subtotal - discount_amount > 0 THEN subtotal - discount_amount ELSE 0 END,
               0.00, total_amount
        FROM billing_invoices
    """))

    op.create_table(
        "billing_payment_allocations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("payment_id", sa.Integer(), nullable=False),
        sa.Column("invoice_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount > 0", name=op.f("ck_billing_payment_allocations_payment_allocation_positive_amount")),
        sa.ForeignKeyConstraint(["payment_id"], ["billing_payments.id"], name=op.f("fk_billing_payment_allocations_payment_id_billing_payments"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["invoice_id"], ["billing_invoices.id"], name=op.f("fk_billing_payment_allocations_invoice_id_billing_invoices"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_billing_payment_allocations")),
        sa.UniqueConstraint("payment_id", "invoice_id", name=op.f("uq_billing_payment_allocation_payment_invoice")),
    )
    op.create_index("ix_billing_payment_allocations_invoice", "billing_payment_allocations", ["invoice_id"])
    op.execute(sa.text("""
        INSERT INTO billing_payment_allocations (payment_id, invoice_id, amount)
        SELECT id, invoice_id, amount FROM billing_payments
    """))

    op.create_table(
        "billing_invoice_adjustments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("invoice_id", sa.Integer(), nullable=False),
        sa.Column("amount_delta", sa.Numeric(12, 2), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("created_by_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount_delta <> 0", name=op.f("ck_billing_invoice_adjustments_invoice_adjustment_nonzero")),
        sa.ForeignKeyConstraint(["invoice_id"], ["billing_invoices.id"], name=op.f("fk_billing_invoice_adjustments_invoice_id_billing_invoices"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_id"], ["operations_accounts.id"], name=op.f("fk_billing_invoice_adjustments_created_by_id_operations_accounts"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_billing_invoice_adjustments")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_billing_invoice_adjustment_idempotency")),
    )
    op.create_index("ix_billing_invoice_adjustments_invoice", "billing_invoice_adjustments", ["invoice_id", "created_at"])

    op.create_table(
        "payroll_instructor_rates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("instructor_id", sa.Integer(), nullable=False),
        sa.Column("hourly_rate", sa.Numeric(12, 2), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("hourly_rate > 0", name=op.f("ck_payroll_instructor_rates_instructor_rate_positive")),
        sa.ForeignKeyConstraint(["instructor_id"], ["instructors.id"], name=op.f("fk_payroll_instructor_rates_instructor_id_instructors"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_id"], ["operations_accounts.id"], name=op.f("fk_payroll_instructor_rates_created_by_id_operations_accounts"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_instructor_rates")),
        sa.UniqueConstraint("instructor_id", "effective_from", name=op.f("uq_payroll_instructor_rate_start")),
    )
    op.create_index("ix_payroll_instructor_rates_period", "payroll_instructor_rates", ["instructor_id", "effective_from", "effective_to"])

    op.create_table(
        "payroll_teaching_records",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("booking_id", sa.Integer(), nullable=False),
        sa.Column("instructor_id", sa.Integer(), nullable=False),
        sa.Column("actual_minutes", sa.Integer(), nullable=False),
        sa.Column("taught_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_by_id", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("actual_minutes > 0", name=op.f("ck_payroll_teaching_records_teaching_record_positive_minutes")),
        sa.ForeignKeyConstraint(["booking_id"], ["bookings.id"], name=op.f("fk_payroll_teaching_records_booking_id_bookings"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["instructor_id"], ["instructors.id"], name=op.f("fk_payroll_teaching_records_instructor_id_instructors"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["recorded_by_id"], ["operations_accounts.id"], name=op.f("fk_payroll_teaching_records_recorded_by_id_operations_accounts"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_teaching_records")),
        sa.UniqueConstraint("booking_id", name=op.f("uq_payroll_teaching_booking")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_payroll_teaching_records_idempotency_key")),
    )
    op.create_index("ix_payroll_teaching_record_instructor", "payroll_teaching_records", ["instructor_id", "taught_at"])

    op.create_table(
        "payroll_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("created_by_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("end_at > start_at", name=op.f("ck_payroll_runs_payroll_run_valid_period")),
        sa.CheckConstraint("status IN ('draft', 'partial', 'paid')", name=op.f("ck_payroll_runs_payroll_run_status")),
        sa.ForeignKeyConstraint(["created_by_id"], ["operations_accounts.id"], name=op.f("fk_payroll_runs_created_by_id_operations_accounts"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_runs")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_payroll_run_idempotency")),
    )
    op.create_index("ix_payroll_runs_period", "payroll_runs", ["start_at", "end_at"])

    op.create_table(
        "payroll_lines",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("teaching_record_id", sa.Integer(), nullable=False),
        sa.Column("booking_id", sa.Integer(), nullable=False),
        sa.Column("instructor_id", sa.Integer(), nullable=False),
        sa.Column("actual_minutes", sa.Integer(), nullable=False),
        sa.Column("hourly_rate", sa.Numeric(12, 2), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.CheckConstraint("actual_minutes > 0 AND hourly_rate > 0 AND amount > 0", name=op.f("ck_payroll_lines_payroll_line_positive_values")),
        sa.ForeignKeyConstraint(["run_id"], ["payroll_runs.id"], name=op.f("fk_payroll_lines_run_id_payroll_runs"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["teaching_record_id"], ["payroll_teaching_records.id"], name=op.f("fk_payroll_lines_teaching_record_id_payroll_teaching_records"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["booking_id"], ["bookings.id"], name=op.f("fk_payroll_lines_booking_id_bookings"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["instructor_id"], ["instructors.id"], name=op.f("fk_payroll_lines_instructor_id_instructors"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_lines")),
        sa.UniqueConstraint("teaching_record_id", name=op.f("uq_payroll_line_teaching_record")),
    )
    op.create_index("ix_payroll_lines_instructor", "payroll_lines", ["run_id", "instructor_id"])

    op.create_table(
        "payroll_adjustments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("instructor_id", sa.Integer(), nullable=True),
        sa.Column("amount_delta", sa.Numeric(12, 2), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("created_by_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount_delta <> 0", name=op.f("ck_payroll_adjustments_payroll_adjustment_nonzero")),
        sa.ForeignKeyConstraint(["run_id"], ["payroll_runs.id"], name=op.f("fk_payroll_adjustments_run_id_payroll_runs"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["instructor_id"], ["instructors.id"], name=op.f("fk_payroll_adjustments_instructor_id_instructors"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by_id"], ["operations_accounts.id"], name=op.f("fk_payroll_adjustments_created_by_id_operations_accounts"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_adjustments")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_payroll_adjustment_idempotency")),
    )

    op.create_table(
        "payroll_payments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("instructor_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("method", sa.String(16), nullable=False),
        sa.Column("reference", sa.String(160), nullable=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("recorded_by_id", sa.Integer(), nullable=False),
        sa.CheckConstraint("amount > 0", name=op.f("ck_payroll_payments_payroll_payment_positive_amount")),
        sa.CheckConstraint("method IN ('cash', 'card', 'upi', 'bank_transfer')", name=op.f("ck_payroll_payments_payroll_payment_method")),
        sa.ForeignKeyConstraint(["run_id"], ["payroll_runs.id"], name=op.f("fk_payroll_payments_run_id_payroll_runs"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["instructor_id"], ["instructors.id"], name=op.f("fk_payroll_payments_instructor_id_instructors"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["recorded_by_id"], ["operations_accounts.id"], name=op.f("fk_payroll_payments_recorded_by_id_operations_accounts"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payroll_payments")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_payroll_payment_idempotency")),
    )


def downgrade():
    op.drop_table("payroll_payments")
    op.drop_table("payroll_adjustments")
    op.drop_index("ix_payroll_lines_instructor", table_name="payroll_lines")
    op.drop_table("payroll_lines")
    op.drop_index("ix_payroll_runs_period", table_name="payroll_runs")
    op.drop_table("payroll_runs")
    op.drop_index("ix_payroll_teaching_record_instructor", table_name="payroll_teaching_records")
    op.drop_table("payroll_teaching_records")
    op.drop_index("ix_payroll_instructor_rates_period", table_name="payroll_instructor_rates")
    op.drop_table("payroll_instructor_rates")
    op.drop_index("ix_billing_invoice_adjustments_invoice", table_name="billing_invoice_adjustments")
    op.drop_table("billing_invoice_adjustments")
    op.drop_index("ix_billing_payment_allocations_invoice", table_name="billing_payment_allocations")
    op.drop_table("billing_payment_allocations")
    op.drop_index("ix_billing_invoice_lines_invoice", table_name="billing_invoice_lines")
    op.drop_table("billing_invoice_lines")
    op.drop_table("billing_settings")
    with op.batch_alter_table("billing_payments") as batch:
        batch.drop_constraint(op.f("ck_billing_payments_payment_method"), type_="check")
        batch.create_check_constraint(op.f("ck_billing_payments_payment_method"), "method IN ('cash', 'upi')")
    op.drop_column("billing_invoices", "payer_gstin")
    op.drop_constraint("fk_billing_invoices_payer_id_operations_accounts", "billing_invoices", type_="foreignkey")
    op.drop_column("billing_invoices", "payer_id")
    op.drop_column("billing_invoices", "payer_name")
    op.drop_column("billing_invoices", "place_of_supply_state_code")
    op.drop_column("billing_invoices", "supplier_address")
    op.drop_column("billing_invoices", "supplier_state_code")
    op.drop_column("billing_invoices", "supplier_gstin")
    op.drop_column("billing_invoices", "supplier_name")
    op.drop_constraint("ck_billing_invoices_invoice_nonnegative_tax", "billing_invoices", type_="check")
    op.drop_column("billing_invoices", "tax_amount")
    op.drop_column("billing_invoices", "source")
