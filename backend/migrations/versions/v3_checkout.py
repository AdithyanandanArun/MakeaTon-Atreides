"""Persist hosted checkout attempts."""
from alembic import op
import sqlalchemy as sa

revision = "v3_checkout"
down_revision = "v3_delivery"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("billing_checkout_orders",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("billing_invoices.id"), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("operations_accounts.id"), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("provider_order_id", sa.String(100), unique=True),
        sa.Column("provider_payment_id", sa.String(100), unique=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("payment_id", sa.Integer(), sa.ForeignKey("billing_payments.id")))
    op.create_index("ix_billing_checkout_orders_invoice_id", "billing_checkout_orders", ["invoice_id"])


def downgrade():
    op.drop_index("ix_billing_checkout_orders_invoice_id", table_name="billing_checkout_orders")
    op.drop_table("billing_checkout_orders")
