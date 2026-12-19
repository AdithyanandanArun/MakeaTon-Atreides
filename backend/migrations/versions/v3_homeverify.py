"""Record the lesson context confirmed during home-stop review."""
from alembic import op
import sqlalchemy as sa

revision = "v3_homeverify"
down_revision = "v3_routeplus"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("route_home_requests", sa.Column("reviewed_context", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("route_home_requests", "reviewed_context")
