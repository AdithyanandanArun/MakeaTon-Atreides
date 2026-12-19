"""Private learner preferences and explicit male instructor selection."""

import sqlalchemy as sa
from alembic import op

revision = "v3_student_setup"
down_revision = "v3_pdf_data"


def upgrade():
    op.add_column("students", sa.Column("setup", sa.JSON(), nullable=True))
    op.add_column(
        "student_matching_preferences",
        sa.Column(
            "male_instructor", sa.Boolean(), nullable=False, server_default="false"
        ),
    )


def downgrade():
    op.drop_column("student_matching_preferences", "male_instructor")
    op.drop_column("students", "setup")
