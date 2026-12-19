"""Persist notification worker jobs."""
from alembic import op
import sqlalchemy as sa

revision = "v3_jobs"
down_revision = "v3_delivery"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "notification_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("unique_key", sa.String(200), nullable=False, unique=True),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("lease_token", sa.String(36)),
        sa.Column("last_error", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('pending','running','succeeded','failed')", name=op.f('ck_notification_jobs_status')),
    )
    op.create_index("ix_notification_jobs_due", "notification_jobs", ["status", "available_at"])
    op.create_index("ix_notification_jobs_lease", "notification_jobs", ["status", "lease_until"])


def downgrade():
    op.drop_index("ix_notification_jobs_lease", table_name="notification_jobs")
    op.drop_index("ix_notification_jobs_due", table_name="notification_jobs")
    op.drop_table("notification_jobs")
