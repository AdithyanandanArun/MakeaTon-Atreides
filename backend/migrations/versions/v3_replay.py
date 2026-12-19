"""Store transactional booking idempotency responses."""
from alembic import op
import sqlalchemy as sa

revision = "v3_replay"
down_revision = "v3_operations"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "scheduling_booking_replays",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("operations_accounts.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("request_key", sa.String(128), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("response", sa.JSON(), nullable=True),
    )
    op.create_index("uq_scheduling_booking_replay_actor_key", "scheduling_booking_replays", ["actor_id", "request_key"], unique=True)


def downgrade():
    op.drop_index("uq_scheduling_booking_replay_actor_key", table_name="scheduling_booking_replays")
    op.drop_table("scheduling_booking_replays")
