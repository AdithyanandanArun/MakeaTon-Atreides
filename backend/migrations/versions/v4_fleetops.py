"""Add configurable fleet score weights."""
import sqlalchemy as sa
from alembic import op

revision = "v4_fleetops"
down_revision = "v3_vehicle_profile"


def upgrade():
    for name in ("fuel_weight", "service_weight", "cost_weight", "breakdown_weight"):
        op.add_column("fleet_score_targets", sa.Column(name, sa.Numeric(5, 2), nullable=False, server_default="25"))
    op.add_column("fleet_score_targets", sa.Column("downtime_weight", sa.Numeric(5, 2), nullable=False, server_default="0"))
    op.add_column("fleet_score_targets", sa.Column("max_downtime_hours", sa.Numeric(10, 2), nullable=False, server_default="24"))


def downgrade():
    op.drop_column("fleet_score_targets", "max_downtime_hours")
    op.drop_column("fleet_score_targets", "downtime_weight")
    for name in ("breakdown_weight", "cost_weight", "service_weight", "fuel_weight"):
        op.drop_column("fleet_score_targets", name)
