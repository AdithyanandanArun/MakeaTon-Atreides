"""Store a learner’s preferred course and extra sessions before approval."""

import sqlalchemy as sa
from alembic import op

revision = "v4_course_choices"
down_revision = "v4_password_resets"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("registrations", sa.Column("requested_course_id", sa.Integer(), nullable=True))
    op.add_column("registrations", sa.Column("requested_extra_lessons", sa.Integer(), nullable=False, server_default="0"))
    op.create_foreign_key("fk_registrations_requested_course_id_courses", "registrations", "courses",
                          ["requested_course_id"], ["id"])
    op.create_check_constraint(op.f("ck_registrations_requested_extra_lessons"), "registrations",
                               "requested_extra_lessons BETWEEN 0 AND 100")
    op.add_column("billing_invoices", sa.Column("registration_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_billing_invoices_registration_id_registrations", "billing_invoices",
                          "registrations", ["registration_id"], ["id"])
    op.create_unique_constraint("uq_billing_invoices_registration_id", "billing_invoices", ["registration_id"])


def downgrade():
    op.drop_constraint("uq_billing_invoices_registration_id", "billing_invoices", type_="unique")
    op.drop_constraint("fk_billing_invoices_registration_id_registrations", "billing_invoices", type_="foreignkey")
    op.drop_column("billing_invoices", "registration_id")
    op.drop_constraint(op.f("ck_registrations_requested_extra_lessons"), "registrations", type_="check")
    op.drop_constraint("fk_registrations_requested_course_id_courses", "registrations", type_="foreignkey")
    op.drop_column("registrations", "requested_extra_lessons")
    op.drop_column("registrations", "requested_course_id")
