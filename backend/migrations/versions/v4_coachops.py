"""Keep the suggested objective and the coach's reason for changes."""
from alembic import op
import sqlalchemy as sa

revision = "v4_coachops"
down_revision = "v3_vehicle_profile"


def upgrade():
    op.add_column("lesson_assessments", sa.Column("suggested_objective", sa.Text(), nullable=True))
    op.add_column("lesson_assessments", sa.Column("override_reason", sa.Text(), nullable=True))


def downgrade():
    op.drop_column("lesson_assessments", "override_reason")
    op.drop_column("lesson_assessments", "suggested_objective")
