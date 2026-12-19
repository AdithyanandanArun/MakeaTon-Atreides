"""Share bounded, expiring authentication budgets across API replicas."""

import sqlalchemy as sa
from alembic import op

revision = "v2_security"
down_revision = "0007_booking_preferences"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "auth_budgets",
        sa.Column("bucket", sa.String(64), primary_key=True),
        sa.Column("window", sa.BigInteger(), nullable=False),
        sa.Column("requests", sa.Integer(), nullable=False),
    )
    op.create_index("ix_auth_budgets_window", "auth_budgets", ["window"])


def downgrade():
    op.drop_table("auth_budgets")
