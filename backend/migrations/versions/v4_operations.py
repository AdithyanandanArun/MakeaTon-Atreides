"""Merge concurrent school operations upgrades without changing existing rows."""
revision = "v4_operations"
down_revision = ("v4_disrupt", "v4_clockops", "v4_coachops", "v4_fleetops", "v4_learnerops")


def upgrade():
    pass


def downgrade():
    pass
