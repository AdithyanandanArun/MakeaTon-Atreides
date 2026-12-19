"""Attribute trial approvals to their original lead and retain enquiry channels."""
from alembic import op
import sqlalchemy as sa

revision = "v2_family_audit"
down_revision = "v2_release"
branch_labels = None
depends_on = None

OLD = "'walk_in', 'phone', 'website', 'referral', 'social_media', 'other'"


def _sources(values):
    name = op.f("ck_enquiries_valid_source")
    op.drop_constraint(name, "enquiries", type_="check")
    op.create_check_constraint(name, "enquiries", f"source IN ({values})")


def upgrade():
    _sources(OLD + ", 'whatsapp', 'parent'")
    # Existing registrations have no authoritative lead ID. Do not guess by phone.
    op.add_column("registrations", sa.Column("enquiry_id", sa.Integer(), nullable=True))
    op.create_foreign_key(op.f("fk_registrations_enquiry_id_enquiries"), "registrations",
                          "enquiries", ["enquiry_id"], ["id"])


def downgrade():
    op.drop_constraint(op.f("fk_registrations_enquiry_id_enquiries"), "registrations", type_="foreignkey")
    op.drop_column("registrations", "enquiry_id")
    op.execute("""UPDATE enquiries SET source_detail = LEFT(concat_ws(' - ', source, source_detail), 160),
                   source = 'other' WHERE source IN ('whatsapp', 'parent')""")
    _sources(OLD)
