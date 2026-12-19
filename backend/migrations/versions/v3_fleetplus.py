"""Fleet score targets, receipt-backed reimbursements and driving turns."""

import sqlalchemy as sa
from alembic import op

revision = "v3_fleetplus"
down_revision = "v2_assurance"
branch_labels = depends_on = None

NOW = sa.text("now()")


def upgrade():
    op.create_table(
        "fleet_score_targets",
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("fuel_km_per_litre", sa.Numeric(8, 2), nullable=False),
        sa.Column("service_adherence_pct", sa.Numeric(5, 2), nullable=False),
        sa.Column("max_cost_per_km", sa.Numeric(10, 2), nullable=False),
        sa.Column("max_breakdowns_per_1000km", sa.Numeric(8, 2), nullable=False),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.CheckConstraint("fuel_km_per_litre > 0", name=op.f("ck_fleet_score_targets_fuel_positive")),
        sa.CheckConstraint("service_adherence_pct BETWEEN 1 AND 100", name=op.f("ck_fleet_score_targets_service_range")),
        sa.CheckConstraint("max_cost_per_km > 0", name=op.f("ck_fleet_score_targets_cost_positive")),
        sa.CheckConstraint("max_breakdowns_per_1000km > 0", name=op.f("ck_fleet_score_targets_breakdown_positive")),
        sa.ForeignKeyConstraint(["updated_by"], ["operations_accounts.id"],
                                name=op.f("fk_fleet_score_targets_updated_by_operations_accounts")),
        sa.PrimaryKeyConstraint("category", name=op.f("pk_fleet_score_targets")),
    )
    op.create_table(
        "fleet_reimbursements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("booking_id", sa.Integer(), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=False),
        sa.Column("claimant_id", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(16), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("expense_date", sa.Date(), nullable=False),
        sa.Column("description", sa.String(450), nullable=False),
        sa.Column("litres", sa.Numeric(12, 3), nullable=True),
        sa.Column("odometer", sa.Integer(), nullable=True),
        sa.Column("receipt_filename", sa.String(180), nullable=False),
        sa.Column("receipt_media_type", sa.String(80), nullable=False),
        sa.Column("receipt_sha256", sa.String(64), nullable=False),
        sa.Column("receipt_content", sa.LargeBinary(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("decision_reason", sa.String(450), nullable=True),
        sa.Column("decided_by", sa.Integer(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expense_id", sa.Integer(), nullable=True),
        sa.Column("payment_reference", sa.String(200), nullable=True),
        sa.Column("reimbursed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False),
        sa.CheckConstraint("amount > 0", name=op.f("ck_fleet_reimbursements_positive_amount")),
        sa.CheckConstraint(
            "status IN ('pending', 'needs_correction', 'approved', 'rejected', 'reimbursed')",
            name=op.f("ck_fleet_reimbursements_valid_status")),
        sa.ForeignKeyConstraint(["booking_id"], ["bookings.id"], name=op.f("fk_fleet_reimbursements_booking_id_bookings")),
        sa.ForeignKeyConstraint(["vehicle_id"], ["vehicles.id"], name=op.f("fk_fleet_reimbursements_vehicle_id_vehicles")),
        sa.ForeignKeyConstraint(["claimant_id"], ["operations_accounts.id"],
                                name=op.f("fk_fleet_reimbursements_claimant_id_operations_accounts")),
        sa.ForeignKeyConstraint(["decided_by"], ["operations_accounts.id"],
                                name=op.f("fk_fleet_reimbursements_decided_by_operations_accounts")),
        sa.ForeignKeyConstraint(["expense_id"], ["report_expenses.id"],
                                name=op.f("fk_fleet_reimbursements_expense_id_report_expenses")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fleet_reimbursements")),
        sa.UniqueConstraint("expense_id", name=op.f("uq_fleet_reimbursements_expense_id")),
    )
    for column in ("booking_id", "vehicle_id", "claimant_id"):
        op.create_index(op.f(f"ix_fleet_reimbursements_{column}"), "fleet_reimbursements", [column])
    live = sa.text("status <> 'rejected'")
    op.create_index("uq_reimbursement_receipt", "fleet_reimbursements", ["receipt_sha256"], unique=True,
                    postgresql_where=live, sqlite_where=live)
    op.create_index("uq_reimbursement_cost", "fleet_reimbursements",
                    ["booking_id", "category", "amount", "expense_date"], unique=True,
                    postgresql_where=live, sqlite_where=live)
    op.create_table(
        "vehicle_driving_turns",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("booking_id", sa.Integer(), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.CheckConstraint("role IN ('student', 'instructor')", name=op.f("ck_vehicle_driving_turns_valid_role")),
        sa.CheckConstraint("ended_at IS NULL OR ended_at > started_at",
                           name=op.f("ck_vehicle_driving_turns_positive_duration")),
        sa.ForeignKeyConstraint(["booking_id"], ["bookings.id"], name=op.f("fk_vehicle_driving_turns_booking_id_bookings")),
        sa.ForeignKeyConstraint(["vehicle_id"], ["vehicles.id"], name=op.f("fk_vehicle_driving_turns_vehicle_id_vehicles")),
        sa.ForeignKeyConstraint(["actor_id"], ["operations_accounts.id"],
                                name=op.f("fk_vehicle_driving_turns_actor_id_operations_accounts")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vehicle_driving_turns")),
    )
    op.create_index(op.f("ix_vehicle_driving_turns_booking_id"), "vehicle_driving_turns", ["booking_id"])
    op.create_index("ix_driving_turn_vehicle_time", "vehicle_driving_turns", ["vehicle_id", "started_at"])
    open_turn = sa.text("ended_at IS NULL")
    op.create_index("uq_driving_turn_open", "vehicle_driving_turns", ["booking_id"], unique=True,
                    postgresql_where=open_turn, sqlite_where=open_turn)


def downgrade():
    op.drop_table("vehicle_driving_turns")
    op.drop_table("fleet_reimbursements")
    op.drop_table("fleet_score_targets")
