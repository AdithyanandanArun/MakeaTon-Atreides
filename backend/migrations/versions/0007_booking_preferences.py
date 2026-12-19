"""Persist weekly booking preferences for the shared operations account."""
from alembic import op
import sqlalchemy as sa

revision = "0007_booking_preferences"
down_revision = "0006_journey_snapshots"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("operations_accounts", sa.Column("preferred_windows", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("operations_accounts", "preferred_windows")
