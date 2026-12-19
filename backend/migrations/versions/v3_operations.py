"""Join resource allocation, payments, recovery, jobs and school settings."""
revision = "v3_operations"
down_revision = ("v3_checkout", "v3_physical", "v3_policy", "v3_jobs", "v3_recovery", "v3_milestones")
branch_labels = None
depends_on = None


def upgrade():
    pass


def downgrade():
    pass
