"""Track manager-issued temporary passwords that must be replaced before normal access."""
import sqlalchemy as sa
from alembic import op

revision = "v3_authplus"
down_revision = "v2_assurance"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("accounts", sa.Column(
        "must_change_password", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column("accounts", sa.Column("temporary_expires_at", sa.DateTime(timezone=True)))


def downgrade():
    op.drop_column("accounts", "temporary_expires_at")
    op.drop_column("accounts", "must_change_password")
