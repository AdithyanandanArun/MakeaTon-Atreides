"""Add automatic booking consent, provisional reservations, calls and outcome idempotency."""
from alembic import op
import sqlalchemy as sa

revision = "v3_autobook"
down_revision = "v2_assurance"
branch_labels = None
depends_on = None

_ts = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "automation_settings",
        sa.Column("student_id", sa.Integer(), sa.ForeignKey("students.id"), primary_key=True),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("route_id", sa.Integer(), sa.ForeignKey("routes.id"), nullable=False),
        sa.Column("pickup", sa.String(240)),
        sa.Column("dropoff", sa.String(240)),
        sa.Column("instructor_id", sa.Integer(), sa.ForeignKey("instructors.id")),
        sa.Column("deadline_at", _ts, nullable=False),
        sa.Column("opted_in", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("call_consent", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("state", sa.String(10), nullable=False, server_default="armed"),
        sa.Column("set_by", sa.Integer(), sa.ForeignKey("operations_accounts.id"), nullable=False),
        sa.Column("updated_at", _ts, nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("state IN ('armed', 'booked', 'expired', 'closed')", name=op.f("ck_automation_settings_valid_state")),
        sa.CheckConstraint("category IN ('two_wheeler', 'four_wheeler')", name=op.f("ck_automation_settings_valid_category")),
    )
    op.create_table(
        "automation_bookings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("student_id", sa.Integer(), sa.ForeignKey("students.id"), nullable=False),
        sa.Column("booking_id", sa.Integer(), sa.ForeignKey("bookings.id"), nullable=False, unique=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="provisional"),
        sa.Column("expires_at", _ts, nullable=False),
        sa.Column("needs_followup", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("followup_note", sa.String(500)),
        sa.Column("created_at", _ts, nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_at", _ts),
        sa.CheckConstraint("status IN ('provisional', 'confirmed', 'expired', 'cancelled')", name=op.f("ck_automation_bookings_valid_status")),
    )
    op.create_index("uq_automation_one_provisional", "automation_bookings", ["student_id"], unique=True,
                    postgresql_where=sa.text("status = 'provisional'"))
    op.create_table(
        "automation_calls",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("auto_booking_id", sa.Integer(), sa.ForeignKey("automation_bookings.id"), nullable=False, unique=True),
        sa.Column("status", sa.String(10), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", _ts, nullable=False),
        sa.Column("provider_ref", sa.String(128)),
        sa.Column("last_error", sa.String(255)),
        sa.CheckConstraint("status IN ('pending', 'placed', 'done', 'fallback', 'cancelled')", name=op.f("ck_automation_calls_valid_status")),
    )
    op.create_index("ix_automation_calls_due", "automation_calls", ["status", "next_attempt_at"])
    op.create_table(
        "automation_outcomes",
        sa.Column("event_id", sa.String(128), primary_key=True),
        sa.Column("call_id", sa.Integer(), sa.ForeignKey("automation_calls.id"), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("created_at", _ts, nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    for table in ("automation_outcomes", "automation_calls", "automation_bookings", "automation_settings"):
        op.drop_table(table)
