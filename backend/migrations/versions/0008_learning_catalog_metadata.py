"""Add curated catalog provenance, language and journey-stage metadata to learning tables."""
from alembic import op
import sqlalchemy as sa

revision = "0008_learning_catalog_metadata"
down_revision = "0007_booking_preferences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("learning_resources", sa.Column("journey_stage", sa.String(length=32), nullable=True))
    op.add_column(
        "learning_resources",
        sa.Column("language", sa.String(length=16), nullable=False, server_default="en"),
    )
    op.add_column("learning_resources", sa.Column("source_publisher", sa.String(length=200), nullable=True))
    op.add_column("learning_resources", sa.Column("source_url", sa.String(length=500), nullable=True))
    op.add_column("learning_resources", sa.Column("verified_at", sa.Date(), nullable=True))
    op.create_check_constraint(
        "learning_resource_journey_stage_valid",
        "learning_resources",
        "journey_stage IS NULL OR journey_stage IN ('pre_ll_theory', 'practical_training', 'driving_test_prep')",
    )
    op.create_index("ix_learning_resources_stage", "learning_resources", ["journey_stage"])

    op.add_column("learning_questions", sa.Column("source_publisher", sa.String(length=200), nullable=True))
    op.add_column("learning_questions", sa.Column("source_url", sa.String(length=500), nullable=True))


def downgrade() -> None:
    op.drop_column("learning_questions", "source_url")
    op.drop_column("learning_questions", "source_publisher")

    op.drop_index("ix_learning_resources_stage", table_name="learning_resources")
    op.drop_constraint(
        "ck_learning_resources_learning_resource_journey_stage_valid",
        "learning_resources",
        type_="check",
    )
    op.drop_column("learning_resources", "verified_at")
    op.drop_column("learning_resources", "source_url")
    op.drop_column("learning_resources", "source_publisher")
    op.drop_column("learning_resources", "language")
    op.drop_column("learning_resources", "journey_stage")
