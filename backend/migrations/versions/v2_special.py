"""Add dedicated capacity and reservations for simulator/theory sessions.

"""

from alembic import op
import sqlalchemy as sa


revision = "v2_special"
down_revision = ("v2_bridge", "v2_capacity")
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "scheduling_special_capacity",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("simulator_limit", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("theory_limit", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("id = 1", name=op.f("ck_scheduling_special_capacity_singleton")),
        sa.CheckConstraint(
            "simulator_limit > 0 AND theory_limit > 0",
            name=op.f("ck_scheduling_special_capacity_positive_limits"),
        ),
    )
    op.bulk_insert(
        sa.table(
            "scheduling_special_capacity",
            sa.column("id", sa.Integer()),
            sa.column("simulator_limit", sa.Integer()),
            sa.column("theory_limit", sa.Integer()),
        ),
        [{"id": 1, "simulator_limit": 1, "theory_limit": 1}],
    )

    op.create_table(
        "scheduling_special_sessions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("course_enrolment_id", sa.Integer(), nullable=False),
        sa.Column("session_type", sa.String(length=16), nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="reserved"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "session_type IN ('simulator', 'theory')",
            name=op.f("ck_scheduling_special_sessions_valid_session_type"),
        ),
        sa.CheckConstraint("end_at > start_at", name=op.f("ck_scheduling_special_sessions_valid_time_range")),
        sa.CheckConstraint(
            "status IN ('reserved', 'completed', 'cancelled')",
            name=op.f("ck_scheduling_special_sessions_valid_status"),
        ),
        sa.ForeignKeyConstraint(
            ["student_id"], ["students.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["course_enrolment_id"], ["course_enrolments.id"], ondelete="RESTRICT"
        ),
    )
    op.create_index(
        "ix_scheduling_special_type_start",
        "scheduling_special_sessions",
        ["session_type", "status", "start_at"],
    )
    op.create_index(
        "ix_scheduling_special_student_start",
        "scheduling_special_sessions",
        ["student_id", "start_at"],
    )
    op.execute(
        "ALTER TABLE scheduling_special_sessions "
        "ADD CONSTRAINT excl_special_sessions_student_time "
        "EXCLUDE USING gist (student_id WITH =, "
        "tstzrange(start_at, end_at, '[)') WITH &&) "
        "WHERE (status = 'reserved')"
    )


def downgrade() -> None:
    op.drop_constraint(
        "excl_special_sessions_student_time",
        "scheduling_special_sessions",
        type_="exclude",
    )
    op.drop_index(
        "ix_scheduling_special_student_start", table_name="scheduling_special_sessions"
    )
    op.drop_index(
        "ix_scheduling_special_type_start", table_name="scheduling_special_sessions"
    )
    op.drop_table("scheduling_special_sessions")
    op.drop_table("scheduling_special_capacity")
