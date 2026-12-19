"""Add private instructor handoff history.

Revision ID: v3_coaching
"""
from alembic import op
import sqlalchemy as sa

revision = "v3_coaching"
down_revision = "v2_assurance"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "coaching_handoffs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("assessment_id", sa.String(36), sa.ForeignKey("lesson_assessments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("student_id", sa.String(64), nullable=False),
        sa.Column("instructor_id", sa.String(64), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_coaching_handoffs_student_id", "coaching_handoffs", ["student_id"])


def downgrade():
    op.drop_index("ix_coaching_handoffs_student_id", table_name="coaching_handoffs")
    op.drop_table("coaching_handoffs")
