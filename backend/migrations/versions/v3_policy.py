"""Persist the school operations policy."""
from alembic import op
import sqlalchemy as sa

revision = "v3_policy"
down_revision = "v3_delivery"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "school_policy",
        sa.Column("id", sa.Integer(), primary_key=True),
        *[sa.Column(name, sa.Integer(), nullable=False) for name in (
            "car_minutes", "scooter_minutes", "refresher_minutes", "car_capacity",
            "scooter_capacity", "turnaround_minutes", "cancellation_minutes",
            "travel_before_minutes", "travel_after_minutes")],
        sa.Column("opens", sa.Time(), nullable=False),
        sa.Column("closes", sa.Time(), nullable=False),
        sa.Column("emergency_vehicle_ids", sa.JSON(), nullable=False),
        sa.Column("emergency_instructor_ids", sa.JSON(), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_school_policy_singleton")),
        sa.CheckConstraint("car_minutes > 0 AND scooter_minutes > 0 AND refresher_minutes > 0", name=op.f("ck_school_policy_durations")),
        sa.CheckConstraint("car_capacity > 0 AND scooter_capacity > 0", name=op.f("ck_school_policy_capacities")),
        sa.CheckConstraint("turnaround_minutes >= 0 AND cancellation_minutes >= 0 AND travel_before_minutes >= 0 AND travel_after_minutes >= 0", name=op.f("ck_school_policy_buffers")),
        sa.CheckConstraint("closes > opens", name=op.f("ck_school_policy_hours")),
    )


def downgrade():
    op.drop_table("school_policy")
