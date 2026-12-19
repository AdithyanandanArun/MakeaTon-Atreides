"""Add staff punch/approval/payout tables and approved, once-per-session instructor pay."""
from alembic import op
import sqlalchemy as sa


revision = "v3_payplus"
down_revision = "v2_assurance"
branch_labels = None
depends_on = None

NOW = sa.func.now()


def upgrade():
    with op.batch_alter_table("payroll_teaching_records") as batch:
        batch.add_column(sa.Column("session_key", sa.String(80), server_default="", nullable=False))
        batch.add_column(sa.Column("payable", sa.Boolean(), server_default=sa.true(), nullable=False))
        batch.add_column(sa.Column("approved_by_id", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True))
        batch.create_foreign_key("fk_payroll_teaching_records_approved_by_id_operations_accounts",
                                 "operations_accounts", ["approved_by_id"], ["id"], ondelete="RESTRICT")
    # Historic records were already payable; treat them as approved by their recorder.
    op.execute("UPDATE payroll_teaching_records SET approved_by_id = recorded_by_id, approved_at = created_at")
    op.execute("UPDATE payroll_teaching_records SET session_key = instructor_id || ':' || id")
    op.create_index("uq_payroll_teaching_session_payable", "payroll_teaching_records", ["session_key"],
                    unique=True, sqlite_where=sa.text("payable"), postgresql_where=sa.text("payable"))

    op.create_table(
        "payroll_staff_rates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("staff_id", sa.Integer(), sa.ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("hourly_rate", sa.Numeric(12, 2), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("effective_to", sa.DateTime(timezone=True)),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint("hourly_rate > 0", name=op.f("ck_payroll_staff_rates_staff_rate_positive")),
        sa.UniqueConstraint("staff_id", "effective_from", name=op.f("uq_payroll_staff_rate_start")),
    )
    op.create_table(
        "payroll_staff_payouts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("staff_id", sa.Integer(), sa.ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("method", sa.String(16), nullable=False),
        sa.Column("reference", sa.String(160)),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("paid_by_id", sa.Integer(), sa.ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint("amount > 0 AND minutes > 0", name=op.f("ck_payroll_staff_payouts_staff_payout_positive")),
        sa.CheckConstraint("method IN ('cash', 'card', 'upi', 'bank_transfer')", name=op.f("ck_payroll_staff_payouts_staff_payout_method")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_payroll_staff_payout_idempotency")),
    )
    op.create_table(
        "payroll_staff_time_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("staff_id", sa.Integer(), sa.ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("punch_in_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("punch_out_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("original_in_at", sa.DateTime(timezone=True)),
        sa.Column("original_out_at", sa.DateTime(timezone=True)),
        sa.Column("correction_reason", sa.String(500)),
        sa.Column("corrected_by_id", sa.Integer(), sa.ForeignKey("operations_accounts.id", ondelete="RESTRICT")),
        sa.Column("decided_by_id", sa.Integer(), sa.ForeignKey("operations_accounts.id", ondelete="RESTRICT")),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("decision_note", sa.String(500)),
        sa.Column("payout_id", sa.Integer(), sa.ForeignKey("payroll_staff_payouts.id", ondelete="RESTRICT")),
        sa.Column("paid_rate", sa.Numeric(12, 2)),
        sa.Column("paid_amount", sa.Numeric(12, 2)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint("punch_out_at IS NULL OR punch_out_at > punch_in_at", name=op.f("ck_payroll_staff_time_entries_staff_time_valid_range")),
        sa.CheckConstraint("status IN ('open', 'pending', 'approved', 'rejected')", name=op.f("ck_payroll_staff_time_entries_staff_time_status")),
    )
    op.create_index("uq_payroll_staff_one_open", "payroll_staff_time_entries", ["staff_id"], unique=True,
                    sqlite_where=sa.text("punch_out_at IS NULL"), postgresql_where=sa.text("punch_out_at IS NULL"))
    op.create_index("ix_payroll_staff_time_lookup", "payroll_staff_time_entries", ["staff_id", "punch_in_at"])


def downgrade():
    op.drop_table("payroll_staff_time_entries")
    op.drop_table("payroll_staff_payouts")
    op.drop_table("payroll_staff_rates")
    op.drop_index("uq_payroll_teaching_session_payable", table_name="payroll_teaching_records")
    with op.batch_alter_table("payroll_teaching_records") as batch:
        for column in ("approved_at", "approved_by_id", "payable", "session_key"):
            batch.drop_column(column)
