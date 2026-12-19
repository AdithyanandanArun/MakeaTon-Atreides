"""Attendance schedules and unpaid breaks."""
import sqlalchemy as sa
from alembic import op

revision = "v4_clockops"
down_revision = "v3_vehicle_profile"


def upgrade():
    op.create_table("attendance_schedules", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("entry_id", sa.Integer(), sa.ForeignKey("payroll_staff_time_entries.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("expected_in_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expected_out_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("attendance_breaks", sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("entry_id", sa.Integer(), sa.ForeignKey("payroll_staff_time_entries.id", ondelete="CASCADE"), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table("attendance_breaks")
    op.drop_table("attendance_schedules")
