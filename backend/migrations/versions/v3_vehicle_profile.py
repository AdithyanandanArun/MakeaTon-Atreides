"""Optional fleet photos and manager-reported vehicle readings."""
import sqlalchemy as sa
from alembic import op

revision = "v3_vehicle_profile"
down_revision = "v3_student_setup"


def upgrade():
    op.add_column("vehicles", sa.Column("photo", sa.LargeBinary()))
    op.add_column("vehicles", sa.Column("photo_version", sa.String(32)))
    op.add_column("vehicles", sa.Column("reported_stats", sa.JSON()))


def downgrade():
    for field in ("reported_stats", "photo_version", "photo"):
        op.drop_column("vehicles", field)
