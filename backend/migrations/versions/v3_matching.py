"""Instructor matching preferences and vehicle transmission metadata."""
from alembic import op
import sqlalchemy as sa

revision = "v3_matching"
down_revision = "v2_assurance"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("instructor_matching_profiles",
        sa.Column("instructor_id", sa.Integer, sa.ForeignKey("instructors.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("woman", sa.Boolean, nullable=False, server_default=sa.false()))
    op.create_table("matching_vehicle_transmissions",
        sa.Column("vehicle_id", sa.Integer, sa.ForeignKey("vehicles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("transmission", sa.String(16), nullable=False),
        sa.CheckConstraint("transmission IN ('manual', 'automatic')", name=op.f("ck_matching_vehicle_transmissions_valid_transmission")))
    op.create_table("student_matching_preferences",
        sa.Column("student_id", sa.Integer, sa.ForeignKey("students.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("transmission", sa.String(16), nullable=True),
        sa.Column("woman_instructor", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("windows", sa.JSON, nullable=False),
        sa.CheckConstraint("transmission IS NULL OR transmission IN ('manual', 'automatic')", name=op.f("ck_student_matching_preferences_valid_transmission")))


def downgrade():
    op.drop_table("student_matching_preferences")
    op.drop_table("matching_vehicle_transmissions")
    op.drop_table("instructor_matching_profiles")
