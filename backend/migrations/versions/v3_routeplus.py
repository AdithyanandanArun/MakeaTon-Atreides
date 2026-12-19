"""Ordered route pins and private home-service requests."""
from alembic import op
import sqlalchemy as sa

revision = "v3_routeplus"
down_revision = "v2_assurance"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("routes", sa.Column("stops", sa.JSON(), nullable=True))
    op.create_table(
        "route_home_requests",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("booking_id", sa.Integer(), sa.ForeignKey("bookings.id"), nullable=False),
        sa.Column("student_id", sa.Integer(), sa.ForeignKey("students.id"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("address", sa.String(500), nullable=False),
        sa.Column("latitude", sa.Float()), sa.Column("longitude", sa.Float()),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("operations_accounts.id")),
        sa.Column("review_note", sa.String(500)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_route_home_requests_booking_id", "route_home_requests", ["booking_id"])
    op.create_index("ix_route_home_requests_student_id", "route_home_requests", ["student_id"])


def downgrade():
    op.drop_table("route_home_requests")
    op.drop_column("routes", "stops")
