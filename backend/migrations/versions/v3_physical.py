"""Add physical reservations without modifying historical learner bookings."""
from alembic import op
import sqlalchemy as sa

revision = "v3_physical"
down_revision = "v3_delivery"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "physical_reservations",
        sa.Column("session_id", sa.Integer(), primary_key=True),
        sa.Column("instructor_id", sa.Integer()),
        sa.Column("vehicle_id", sa.Integer(), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.Column("turn_minutes", sa.Integer(), nullable=False),
        sa.Column("turnaround_minutes", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.CheckConstraint("end_at > start_at", name="ck_physical_reservations_valid_time_range"),
        sa.CheckConstraint("capacity > 0 AND turn_minutes > 0 AND turnaround_minutes >= 0", name="ck_physical_reservations_valid_capacity"),
    )
    # Existing group seats retain their original times; no new seats are sold.
    dialect = op.get_context().dialect.name
    minutes = "CAST(EXTRACT(EPOCH FROM (MAX(end_at) - MIN(start_at))) / 60 AS INTEGER)" if dialect == "postgresql" else "CAST((julianday(MAX(end_at)) - julianday(MIN(start_at))) * 1440 + 0.5 AS INTEGER)"
    op.execute(sa.text(f"""INSERT INTO physical_reservations
        (session_id, instructor_id, vehicle_id, start_at, end_at, capacity, turn_minutes, turnaround_minutes, active)
        SELECT COALESCE(session_id, id), MIN(instructor_id), MIN(vehicle_id), MIN(start_at), MAX(end_at),
               COUNT(*), {minutes}, 0, true
        FROM bookings WHERE status IN ('confirmed', 'attended')
        GROUP BY COALESCE(session_id, id)"""))
    if dialect == "postgresql":
        for resource in ("instructor", "vehicle"):
            where = "active AND instructor_id IS NOT NULL" if resource == "instructor" else "active"
            op.execute(f"ALTER TABLE physical_reservations ADD CONSTRAINT excl_physical_{resource}_time EXCLUDE USING gist ({resource}_id WITH =, tstzrange(start_at, end_at, '[)') WITH &&) WHERE ({where})")


def downgrade():
    op.drop_table("physical_reservations")
