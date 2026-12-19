"""Store private follow-up feedback submitted after a passed licence test."""

from alembic import op
import sqlalchemy as sa


revision = "v4_learnerops"
down_revision = "v3_vehicle_profile"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "licence_test_reviews",
        sa.Column("application_id", sa.Integer(), nullable=False),
        sa.Column("rating", sa.Integer(), nullable=False),
        sa.Column("feedback", sa.Text(), nullable=True),
        sa.Column("submitted_by", sa.Uuid(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name="rating_valid"),
        sa.ForeignKeyConstraint(["application_id"], ["licence_applications.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["submitted_by"], ["accounts.id"]),
        sa.PrimaryKeyConstraint("application_id"),
    )


def downgrade():
    op.drop_table("licence_test_reviews")
