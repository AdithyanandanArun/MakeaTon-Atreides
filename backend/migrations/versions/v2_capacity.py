"""Add capacity, instructor availability and lesson journey persistence."""

from alembic import op
import sqlalchemy as sa


revision = "v2_capacity"
down_revision = "0007_booking_preferences"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "scheduling_settings",
        sa.Column("late_cancellation_minutes", sa.Integer(), nullable=False, server_default="180"),
    )
    op.add_column(
        "bookings",
        sa.Column("journey_state", sa.String(length=20), nullable=False, server_default="scheduled"),
    )
    op.add_column(
        "bookings",
        sa.Column("actual_teaching_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "bookings",
        sa.Column("actual_teaching_ended_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_bookings_valid_journey_state"),
        "bookings",
        "journey_state IN ('scheduled', 'en_route', 'arrived', 'in_progress', 'completed', 'cancelled', 'no_show')",
    )
    op.drop_constraint(
        op.f("ck_billing_credit_ledger_credit_ledger_event_type"),
        "billing_credit_ledger",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_billing_credit_ledger_credit_ledger_event_type"),
        "billing_credit_ledger",
        "event_type IN ('purchase', 'reserve', 'complete', 'no_show', 'cancel_release', 'late_cancel', 'expired_release', 'adjustment', 'refund_reversal')",
    )

    op.create_table(
        "booking_journey_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("booking_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=20), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "event_type IN ('en_route', 'arrived', 'in_progress', 'completed', 'location')",
            name=op.f("ck_booking_journey_events_valid_event_type"),
        ),
        sa.CheckConstraint(
            "latitude IS NULL OR latitude BETWEEN -90 AND 90",
            name=op.f("ck_booking_journey_events_valid_latitude"),
        ),
        sa.CheckConstraint(
            "longitude IS NULL OR longitude BETWEEN -180 AND 180",
            name=op.f("ck_booking_journey_events_valid_longitude"),
        ),
        sa.ForeignKeyConstraint(["booking_id"], ["bookings.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["actor_id"], ["operations_accounts.id"]),
    )
    op.create_index(
        "ix_booking_journey_booking_created",
        "booking_journey_events",
        ["booking_id", "created_at"],
    )

    op.create_table(
        "instructor_shifts",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("instructor_id", sa.Integer(), nullable=False),
        sa.Column("weekday", sa.Integer(), nullable=False),
        sa.Column("opens", sa.Time(), nullable=False),
        sa.Column("closes", sa.Time(), nullable=False),
        sa.Column("category", sa.String(length=20), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("weekday BETWEEN 0 AND 6", name=op.f("ck_instructor_shifts_valid_weekday")),
        sa.CheckConstraint("closes > opens", name=op.f("ck_instructor_shifts_valid_window")),
        sa.ForeignKeyConstraint(["instructor_id"], ["instructors.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_instructor_shifts_lookup",
        "instructor_shifts",
        ["instructor_id", "weekday", "active"],
    )

    op.create_table(
        "instructor_availability_blocks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("instructor_id", sa.Integer(), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.String(length=240), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("end_at > start_at", name=op.f("ck_instructor_availability_blocks_valid_time_range")),
        sa.ForeignKeyConstraint(["instructor_id"], ["instructors.id"], ondelete="CASCADE"),
    )
    op.create_index(
        "ix_instructor_blocks_interval",
        "instructor_availability_blocks",
        ["instructor_id", "start_at", "end_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_instructor_blocks_interval", table_name="instructor_availability_blocks")
    op.drop_table("instructor_availability_blocks")
    op.drop_index("ix_instructor_shifts_lookup", table_name="instructor_shifts")
    op.drop_table("instructor_shifts")
    op.drop_index("ix_booking_journey_booking_created", table_name="booking_journey_events")
    op.drop_table("booking_journey_events")
    op.drop_constraint(
        op.f("ck_billing_credit_ledger_credit_ledger_event_type"),
        "billing_credit_ledger",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_billing_credit_ledger_credit_ledger_event_type"),
        "billing_credit_ledger",
        "event_type IN ('purchase', 'reserve', 'complete', 'no_show', 'cancel_release', 'expired_release', 'adjustment', 'refund_reversal')",
    )
    op.drop_constraint(op.f("ck_bookings_valid_journey_state"), "bookings", type_="check")
    op.drop_column("bookings", "actual_teaching_ended_at")
    op.drop_column("bookings", "actual_teaching_started_at")
    op.drop_column("bookings", "journey_state")
    op.drop_column("scheduling_settings", "late_cancellation_minutes")
