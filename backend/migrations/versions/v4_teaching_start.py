"""Preserve the first teaching turn separately from travel and changing participants."""
import sqlalchemy as sa
from alembic import op

revision = "v4_teaching_start"
down_revision = "v4_transfer"


def upgrade():
    op.add_column("physical_reservations", sa.Column("teaching_start_at", sa.DateTime(timezone=True)))
    op.execute("""
        UPDATE physical_reservations AS r SET teaching_start_at = (
            SELECT MIN(b.start_at) FROM bookings AS b
            WHERE COALESCE(b.session_id, b.id) = r.session_id
        )
    """)


def downgrade():
    op.drop_column("physical_reservations", "teaching_start_at")
