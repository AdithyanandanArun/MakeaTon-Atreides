"""Persist recovery cases and emergency reserve settings."""
from alembic import op
import sqlalchemy as sa

revision = "v3_recovery"
down_revision = "v3_delivery"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("recovery_settings", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("reserve_vehicle_ids", sa.JSON(), nullable=False), sa.Column("reserve_instructor_ids", sa.JSON(), nullable=False))
    op.create_table("recovery_cases", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("kind", sa.String(20), nullable=False), sa.Column("vehicle_id", sa.Integer(), sa.ForeignKey("vehicles.id")), sa.Column("instructor_id", sa.Integer(), sa.ForeignKey("instructors.id")), sa.Column("incident_id", sa.Integer(), sa.ForeignKey("vehicle_incidents.id")), sa.Column("block_id", sa.Integer(), sa.ForeignKey("instructor_availability_blocks.id")), sa.Column("start_at", sa.DateTime(timezone=True), nullable=False), sa.Column("end_at", sa.DateTime(timezone=True)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()))


def downgrade():
    op.drop_table("recovery_cases")
    op.drop_table("recovery_settings")
