"""Index document version history.

Revision: v3_proofs
Parent: v2_assurance
"""
from alembic import op

revision = "v3_proofs"
down_revision = "v2_assurance"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_student_documents_history", "student_documents",
                    ["student_id", "kind", "created_at", "id"])


def downgrade():
    op.drop_index("ix_student_documents_history", table_name="student_documents")
