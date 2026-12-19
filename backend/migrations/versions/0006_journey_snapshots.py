"""Add student_lifecycle_snapshots read-model table for journey tracking and dashboards."""
from alembic import op
import sqlalchemy as sa

revision = "0006_journey_snapshots"
down_revision = "0005_notifications"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "student_lifecycle_snapshots",
        sa.Column("student_id", sa.String(length=64), nullable=False),
        sa.Column("student_name", sa.String(length=150), nullable=True),
        sa.Column("vehicle_category", sa.String(length=32), nullable=False, server_default="four_wheeler"),
        sa.Column("registration_status", sa.String(length=32), nullable=False, server_default="new"),
        sa.Column("documents_status", sa.String(length=32), nullable=False, server_default="missing"),
        sa.Column("pending_documents", sa.JSON(), nullable=False),
        sa.Column("learners_licence_status", sa.String(length=32), nullable=False, server_default="not_started"),
        sa.Column("learners_licence_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("learners_licence_number", sa.String(length=64), nullable=True),
        sa.Column("learners_licence_appointment_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("practical_lessons_completed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("practical_lessons_required", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("driving_test_status", sa.String(length=32), nullable=False, server_default="not_started"),
        sa.Column("driving_test_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("driving_test_appointment_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("driving_test_last_result", sa.String(length=24), nullable=True),
        sa.Column("licence_issued", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("licence_number", sa.String(length=64), nullable=True),
        sa.Column("licence_issued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("assigned_instructor_id", sa.String(length=64), nullable=True),
        sa.Column("assigned_instructor_name", sa.String(length=150), nullable=True),
        sa.Column("next_booking", sa.JSON(), nullable=True),
        sa.Column("credits_summary", sa.JSON(), nullable=True),
        sa.Column("upcoming_appointments", sa.JSON(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler', 'both')",
            name="ck_lifecycle_vehicle_category_valid",
        ),
        sa.CheckConstraint(
            "registration_status IN ('new', 'pending_approval', 'enrolled', 'rejected')",
            name="ck_lifecycle_registration_status_valid",
        ),
        sa.CheckConstraint(
            "documents_status IN ('missing', 'pending_review', 'rejected', 'verified')",
            name="ck_lifecycle_documents_status_valid",
        ),
        sa.CheckConstraint(
            "learners_licence_status IN ('not_started', 'applied', 'appointment_booked', 'failed', 'verified')",
            name="ck_lifecycle_ll_status_valid",
        ),
        sa.CheckConstraint(
            "driving_test_status IN ('not_started', 'preparing', 'applied', 'scheduled', 'failed', 'passed')",
            name="ck_lifecycle_dt_status_valid",
        ),
        sa.PrimaryKeyConstraint("student_id", name="pk_student_lifecycle_snapshots"),
    )
    op.create_index(
        "ix_lifecycle_assigned_instructor",
        "student_lifecycle_snapshots",
        ["assigned_instructor_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_lifecycle_assigned_instructor", table_name="student_lifecycle_snapshots")
    op.drop_table("student_lifecycle_snapshots")
