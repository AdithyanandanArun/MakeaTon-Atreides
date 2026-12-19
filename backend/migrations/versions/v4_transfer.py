"""Allow a recovery proposal to transfer one learner to a shared session."""
from alembic import op
import sqlalchemy as sa

revision = "v4_transfer"
down_revision = "v4_operations"


def upgrade():
    op.add_column("recovery_proposals", sa.Column("target_session_id", sa.Integer(), nullable=True))


def downgrade():
    op.drop_column("recovery_proposals", "target_session_id")
