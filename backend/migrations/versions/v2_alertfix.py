"""Deduplicate callback requests per creator while preserving unkeyed calls."""
import sqlalchemy as sa
from alembic import op

revision = "v2_alertfix"
down_revision = "v2_release"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("communication_calls", sa.Column("idempotency_key", sa.String(128)))
    op.add_column("communication_calls", sa.Column("request_hash", sa.String(64)))
    op.create_index("uq_calls_creator_key", "communication_calls", ["created_by", "idempotency_key"], unique=True)


def downgrade():
    op.drop_index("uq_calls_creator_key", table_name="communication_calls")
    op.drop_column("communication_calls", "request_hash")
    op.drop_column("communication_calls", "idempotency_key")
