"""Join the independent FirstGear delivery migrations."""
revision = "v3_delivery"
down_revision = (
    "v3_authplus",
    "v3_autobook",
    "v3_catalogue",
    "v3_coaching",
    "v3_fleetplus",
    "v3_groups",
    "v3_homeverify",
    "v3_intakev3",
    "v3_matching",
    "v3_payplus",
    "v3_proofs",
)
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
