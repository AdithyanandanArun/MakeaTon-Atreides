"""Fleet compliance, disruptions, actual vehicle use and linked costs."""

import sqlalchemy as sa
from alembic import op

revision = "v2_fleet"
down_revision = "0007_booking_preferences"
branch_labels = depends_on = None


def upgrade():
    op.add_column("vehicles", sa.Column("model", sa.String(100)))
    op.add_column("vehicles", sa.Column("dual_control", sa.Boolean()))
    op.create_table(
        "vehicle_documents",
        sa.Column("kind", sa.String(length=80), nullable=False),
        sa.Column("reference", sa.String(length=200), nullable=False),
        sa.Column("expires", sa.Date(), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.Column("current", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["operations_accounts.id"],
            name=op.f("fk_vehicle_documents_actor_id_operations_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["vehicle_id"],
            ["vehicles.id"],
            name=op.f("fk_vehicle_documents_vehicle_id_vehicles"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vehicle_documents")),
    )
    op.create_index(
        "ix_vehicle_documents_validity",
        "vehicle_documents",
        ["current", "expires"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vehicle_documents_vehicle_id"),
        "vehicle_documents",
        ["vehicle_id"],
        unique=False,
    )
    op.create_index(
        "uq_vehicle_current_document",
        "vehicle_documents",
        ["vehicle_id", "kind"],
        unique=True,
        postgresql_where=sa.text("current IS TRUE"),
        sqlite_where=sa.text("current IS TRUE"),
    )
    op.create_table(
        "vehicle_incidents",
        sa.Column("details", sa.String(), nullable=False),
        sa.Column("severity", sa.String(), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by", sa.Integer(), nullable=True),
        sa.Column("resolution", sa.String(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["operations_accounts.id"],
            name=op.f("fk_vehicle_incidents_actor_id_operations_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by"],
            ["operations_accounts.id"],
            name=op.f("fk_vehicle_incidents_resolved_by_operations_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["vehicle_id"],
            ["vehicles.id"],
            name=op.f("fk_vehicle_incidents_vehicle_id_vehicles"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vehicle_incidents")),
    )
    op.create_index(
        op.f("ix_vehicle_incidents_vehicle_id"),
        "vehicle_incidents",
        ["vehicle_id"],
        unique=False,
    )
    op.create_index(
        "uq_vehicle_open_incident",
        "vehicle_incidents",
        ["vehicle_id"],
        unique=True,
        postgresql_where=sa.text("resolved_at IS NULL"),
        sqlite_where=sa.text("resolved_at IS NULL"),
    )
    op.create_table(
        "vehicle_costs",
        sa.Column("expense_id", sa.Integer(), nullable=False),
        sa.Column("incident_id", sa.Integer(), nullable=True),
        sa.Column("reference", sa.String(), nullable=True),
        sa.Column("litres", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("odometer", sa.Integer(), nullable=True),
        sa.Column("next_due", sa.Date(), nullable=True),
        sa.Column("parts", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("labour", sa.Numeric(precision=12, scale=2), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["operations_accounts.id"],
            name=op.f("fk_vehicle_costs_actor_id_operations_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["expense_id"],
            ["report_expenses.id"],
            name=op.f("fk_vehicle_costs_expense_id_report_expenses"),
        ),
        sa.ForeignKeyConstraint(
            ["incident_id"],
            ["vehicle_incidents.id"],
            name=op.f("fk_vehicle_costs_incident_id_vehicle_incidents"),
        ),
        sa.ForeignKeyConstraint(
            ["vehicle_id"],
            ["vehicles.id"],
            name=op.f("fk_vehicle_costs_vehicle_id_vehicles"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vehicle_costs")),
        sa.UniqueConstraint("expense_id", name=op.f("uq_vehicle_costs_expense_id")),
    )
    op.create_index(
        op.f("ix_vehicle_costs_incident_id"),
        "vehicle_costs",
        ["incident_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vehicle_costs_next_due"), "vehicle_costs", ["next_due"], unique=False
    )
    op.create_index(
        op.f("ix_vehicle_costs_vehicle_id"),
        "vehicle_costs",
        ["vehicle_id"],
        unique=False,
    )
    op.create_table(
        "vehicle_fines",
        sa.Column("violation_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("details", sa.String(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("reference", sa.String(), nullable=False),
        sa.Column("driver", sa.String(), nullable=True),
        sa.Column("resolution", sa.String(), nullable=True),
        sa.Column("resolved_by", sa.Integer(), nullable=True),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cost_id", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("amount > 0", name=op.f("ck_vehicle_fines_fine_positive")),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["operations_accounts.id"],
            name=op.f("fk_vehicle_fines_actor_id_operations_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["cost_id"],
            ["vehicle_costs.id"],
            name=op.f("fk_vehicle_fines_cost_id_vehicle_costs"),
        ),
        sa.ForeignKeyConstraint(
            ["resolved_by"],
            ["operations_accounts.id"],
            name=op.f("fk_vehicle_fines_resolved_by_operations_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["vehicle_id"],
            ["vehicles.id"],
            name=op.f("fk_vehicle_fines_vehicle_id_vehicles"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vehicle_fines")),
        sa.UniqueConstraint("cost_id", name=op.f("uq_vehicle_fines_cost_id")),
        sa.UniqueConstraint(
            "vehicle_id", "reference", name=op.f("uq_vehicle_fines_vehicle_id")
        ),
    )
    op.create_index(
        op.f("ix_vehicle_fines_vehicle_id"),
        "vehicle_fines",
        ["vehicle_id"],
        unique=False,
    )
    op.create_table(
        "vehicle_usage",
        sa.Column("booking_id", sa.Integer(), nullable=True),
        sa.Column("driver", sa.String(), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("start_km", sa.Integer(), nullable=True),
        sa.Column("end_km", sa.Integer(), nullable=True),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "end_at > start_at", name=op.f("ck_vehicle_usage_positive_duration")
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["operations_accounts.id"],
            name=op.f("fk_vehicle_usage_actor_id_operations_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["booking_id"],
            ["bookings.id"],
            name=op.f("fk_vehicle_usage_booking_id_bookings"),
        ),
        sa.ForeignKeyConstraint(
            ["vehicle_id"],
            ["vehicles.id"],
            name=op.f("fk_vehicle_usage_vehicle_id_vehicles"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vehicle_usage")),
    )
    op.create_index(
        "ix_vehicle_usage_interval",
        "vehicle_usage",
        ["vehicle_id", "start_at", "end_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vehicle_usage_vehicle_id"),
        "vehicle_usage",
        ["vehicle_id"],
        unique=False,
    )
    op.create_table(
        "vehicle_paper_requirements",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("kind", sa.String(length=80), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vehicle_paper_requirements")),
        sa.UniqueConstraint(
            "category", "kind", name=op.f("uq_vehicle_paper_requirements_category")
        ),
    )
    op.create_table(
        "vehicle_cost_corrections",
        sa.Column("cost_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("original_details", sa.String(), nullable=False),
        sa.Column("original_amount", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("original_litres", sa.Numeric(precision=12, scale=3), nullable=True),
        sa.Column(
            "original_unit_price", sa.Numeric(precision=12, scale=2), nullable=True
        ),
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("vehicle_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["operations_accounts.id"],
            name=op.f("fk_vehicle_cost_corrections_actor_id_operations_accounts"),
        ),
        sa.ForeignKeyConstraint(
            ["cost_id"],
            ["vehicle_costs.id"],
            name=op.f("fk_vehicle_cost_corrections_cost_id_vehicle_costs"),
        ),
        sa.ForeignKeyConstraint(
            ["vehicle_id"],
            ["vehicles.id"],
            name=op.f("fk_vehicle_cost_corrections_vehicle_id_vehicles"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_vehicle_cost_corrections")),
    )
    op.create_index(
        op.f("ix_vehicle_cost_corrections_cost_id"),
        "vehicle_cost_corrections",
        ["cost_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_vehicle_cost_corrections_vehicle_id"),
        "vehicle_cost_corrections",
        ["vehicle_id"],
        unique=False,
    )


def downgrade():
    op.drop_table("vehicle_cost_corrections")
    op.drop_table("vehicle_paper_requirements")
    op.drop_table("vehicle_usage")
    op.drop_table("vehicle_fines")
    op.drop_table("vehicle_costs")
    op.drop_table("vehicle_incidents")
    op.drop_table("vehicle_documents")
    op.drop_column("vehicles", "dual_control")
    op.drop_column("vehicles", "model")
