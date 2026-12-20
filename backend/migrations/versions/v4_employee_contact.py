"""Store the optional employee contact number entered by an Owner."""
from alembic import op
import sqlalchemy as sa

revision = "v4_employee_contact"
down_revision = "v4_teaching_start"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("accounts", sa.Column("employee_phone", sa.String(24), nullable=True))


def downgrade():
    op.drop_column("accounts", "employee_phone")
