"""Persist new private learning PDFs alongside their resource metadata."""
from alembic import op
import sqlalchemy as sa

revision = "v3_pdf_data"
down_revision = "v3_replay"


def upgrade():
    op.add_column("learning_resources", sa.Column("pdf_data", sa.LargeBinary(), nullable=True))


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM learning_resources WHERE pdf_data IS NOT NULL)")):
        raise RuntimeError("Export and restore database PDFs to legacy storage before downgrading")
    op.drop_column("learning_resources", "pdf_data")
