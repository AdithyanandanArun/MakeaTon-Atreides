"""Snapshot approved instalment policy on new invoices."""
from alembic import op
import sqlalchemy as sa

revision = "v3_milestones"
down_revision = "v3_delivery"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("billing_settings", sa.Column("instalments_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("billing_settings", sa.Column("instalment_credit_release", sa.String(24), nullable=False, server_default="proportional"))
    op.add_column("billing_invoices", sa.Column("payment_plan", sa.String(24), nullable=False, server_default="full"))
    op.add_column("billing_invoices", sa.Column("credit_release", sa.String(24), nullable=False, server_default="proportional"))
    op.add_column("billing_invoices", sa.Column("plan_approved_by_id", sa.Integer(), sa.ForeignKey("operations_accounts.id", ondelete="SET NULL"), nullable=True))


def downgrade():
    op.drop_column("billing_invoices", "plan_approved_by_id")
    op.drop_column("billing_invoices", "credit_release")
    op.drop_column("billing_invoices", "payment_plan")
    op.drop_column("billing_settings", "instalment_credit_release")
    op.drop_column("billing_settings", "instalments_enabled")
