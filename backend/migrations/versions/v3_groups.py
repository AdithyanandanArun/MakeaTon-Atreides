"""Shared lesson sessions: seats are bookings grouped by session_id."""
import sqlalchemy as sa
from alembic import op

revision = "v3_groups"
down_revision = "v2_assurance"
branch_labels = None
depends_on = None

RANGE = "tstzrange(start_at, end_at, '[)')"


def _swap(shared: bool) -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    for resource, where in (
        ("instructor", "instructor_id IS NOT NULL AND status IN ('confirmed', 'attended')"),
        ("vehicle", "status IN ('confirmed', 'attended')"),
    ):
        op.drop_constraint(f"excl_bookings_{resource}_time", "bookings")
        session_clause = ", (COALESCE(session_id, id)) WITH <>" if shared else ""
        op.execute(
            f"ALTER TABLE bookings ADD CONSTRAINT excl_bookings_{resource}_time "
            f"EXCLUDE USING gist ({resource}_id WITH =, {RANGE} WITH &&{session_clause}) "
            f"WHERE ({where})"
        )


def upgrade():
    op.add_column("bookings", sa.Column("session_id", sa.Integer(), nullable=True))
    # Every existing booking becomes a one-participant session with the same id.
    op.execute("UPDATE bookings SET session_id = id")
    op.create_index("ix_bookings_session", "bookings", ["session_id"])
    _swap(shared=True)


def downgrade():
    # Shared seats would violate the single-occupant constraints; refuse to lose data silently.
    if op.get_context().dialect.name == "postgresql":
        shared = op.get_bind().scalar(sa.text(
            "SELECT count(*) FROM bookings WHERE status IN ('confirmed','attended') "
            "AND session_id IS NOT NULL AND session_id <> id"
        ))
        if shared:
            raise RuntimeError("Cancel or separate shared lesson seats before downgrading v3_groups.")
    _swap(shared=False)
    op.drop_index("ix_bookings_session", "bookings")
    op.drop_column("bookings", "session_id")
