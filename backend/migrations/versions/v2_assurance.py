"""Join the admission and callback audit revisions."""
revision = "v2_assurance"
down_revision = ("v2_family_audit", "v2_alertfix")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
