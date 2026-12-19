"""Establish a common parent for the three teams' first schema changes."""

revision = "0001_foundation"
down_revision = None


def upgrade() -> None:
    """Record the baseline before feature tables are introduced."""


def downgrade() -> None:
    """The baseline owns no tables."""
