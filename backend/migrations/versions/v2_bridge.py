"""Link invoices to V2 course enrolments for purchase and credit sync."""

from alembic import op
import sqlalchemy as sa


revision = "v2_bridge"
down_revision = ("v2_courses", "v2_finance")
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "billing_invoices",
        sa.Column("enrolment_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_billing_invoices_enrolment_id_course_enrolments"),
        "billing_invoices",
        "course_enrolments",
        ["enrolment_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        op.f("uq_billing_invoices_enrolment_category"),
        "billing_invoices",
        ["enrolment_id", "category"],
        unique=True,
    )


def downgrade():
    op.drop_index(
        op.f("uq_billing_invoices_enrolment_category"),
        table_name="billing_invoices",
    )
    op.drop_constraint(
        op.f("fk_billing_invoices_enrolment_id_course_enrolments"),
        "billing_invoices",
        type_="foreignkey",
    )
    op.drop_column("billing_invoices", "enrolment_id")
