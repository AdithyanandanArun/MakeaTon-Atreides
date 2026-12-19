"""Add learning resources, course enrolment bridge, assignments and completion tracking tables."""
from alembic import op
import sqlalchemy as sa

revision = "0002_learning_resources"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "learning_resources",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("resource_type", sa.String(length=32), nullable=False),
        sa.Column("vehicle_category", sa.String(length=32), nullable=False, server_default="both"),
        sa.Column("topic", sa.String(length=100), nullable=False, server_default="general"),
        sa.Column("youtube_url", sa.String(length=500), nullable=True),
        sa.Column("youtube_video_id", sa.String(length=32), nullable=True),
        sa.Column("pdf_storage_key", sa.String(length=255), nullable=True),
        sa.Column("pdf_filename", sa.String(length=255), nullable=True),
        sa.Column("pdf_content_type", sa.String(length=100), nullable=True),
        sa.Column("pdf_size_bytes", sa.Integer(), nullable=True),
        sa.Column("content_body", sa.Text(), nullable=True),
        sa.Column("road_sign_code", sa.String(length=64), nullable=True),
        sa.Column("road_sign_category", sa.String(length=64), nullable=True),
        sa.Column("estimated_minutes", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "resource_type IN ('youtube', 'pdf', 'theory_lesson', 'traffic_rule', 'road_sign')",
            name="ck_learning_resources_learning_resource_type_valid",
        ),
        sa.CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler', 'both')",
            name="ck_learning_resources_learning_resource_vehicle_category_valid",
        ),
        sa.CheckConstraint(
            "estimated_minutes >= 1",
            name="ck_learning_resources_learning_resource_minutes_positive",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_learning_resources"),
    )
    op.create_index(
        "ix_learning_resources_type_archived",
        "learning_resources",
        ["resource_type", "is_archived"],
    )
    op.create_index("ix_learning_resources_topic", "learning_resources", ["topic"])

    op.create_table(
        "learning_course_enrolments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("student_id", sa.String(length=64), nullable=False),
        sa.Column("course_id", sa.String(length=64), nullable=False),
        sa.Column("vehicle_category", sa.String(length=32), nullable=False, server_default="both"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
        sa.Column("enrolled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('active', 'completed', 'dropped')",
            name="ck_learning_course_enrolments_learning_enrolment_status_valid",
        ),
        sa.CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler', 'both')",
            name="ck_learning_course_enrolments_learning_enrolment_vehicle_category_valid",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_learning_course_enrolments"),
        sa.UniqueConstraint(
            "student_id", "course_id", name="uq_learning_enrolment_student_course"
        ),
    )
    op.create_index(
        "ix_learning_enrolments_student_status",
        "learning_course_enrolments",
        ["student_id", "status"],
    )
    op.create_index(
        "ix_learning_enrolments_course_status",
        "learning_course_enrolments",
        ["course_id", "status"],
    )

    op.create_table(
        "learning_resource_assignments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("resource_id", sa.String(length=36), nullable=False),
        sa.Column("target_type", sa.String(length=16), nullable=False),
        sa.Column("student_id", sa.String(length=64), nullable=True),
        sa.Column("course_id", sa.String(length=64), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("assigned_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(target_type = 'student' AND student_id IS NOT NULL AND course_id IS NULL) OR "
            "(target_type = 'course' AND course_id IS NOT NULL AND student_id IS NULL)",
            name="ck_learning_resource_assignments_learning_assignment_target_valid",
        ),
        sa.ForeignKeyConstraint(
            ["resource_id"],
            ["learning_resources.id"],
            name="fk_learning_resource_assignments_resource_id_learning_resources",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_learning_resource_assignments"),
        sa.UniqueConstraint(
            "resource_id", "student_id", name="uq_learning_assignment_resource_student"
        ),
        sa.UniqueConstraint(
            "resource_id", "course_id", name="uq_learning_assignment_resource_course"
        ),
    )
    op.create_index(
        "ix_learning_assignments_student_id", "learning_resource_assignments", ["student_id"]
    )
    op.create_index(
        "ix_learning_assignments_course_id", "learning_resource_assignments", ["course_id"]
    )
    op.create_index(
        "ix_learning_assignments_resource_id", "learning_resource_assignments", ["resource_id"]
    )

    op.create_table(
        "learning_resource_completions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("student_id", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="not_started"),
        sa.Column("progress_percent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('not_started', 'in_progress', 'completed')",
            name="ck_learning_resource_completions_learning_completion_status_valid",
        ),
        sa.CheckConstraint(
            "progress_percent >= 0 AND progress_percent <= 100",
            name="ck_learning_resource_completions_learning_completion_progress_range",
        ),
        sa.ForeignKeyConstraint(
            ["resource_id"],
            ["learning_resources.id"],
            name="fk_learning_resource_completions_resource_id_learning_resources",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_learning_resource_completions"),
        sa.UniqueConstraint(
            "student_id", "resource_id", name="uq_learning_completion_student_resource"
        ),
    )
    op.create_index(
        "ix_learning_completions_student_status",
        "learning_resource_completions",
        ["student_id", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_learning_completions_student_status", table_name="learning_resource_completions")
    op.drop_table("learning_resource_completions")
    op.drop_index("ix_learning_assignments_resource_id", table_name="learning_resource_assignments")
    op.drop_index("ix_learning_assignments_course_id", table_name="learning_resource_assignments")
    op.drop_index("ix_learning_assignments_student_id", table_name="learning_resource_assignments")
    op.drop_table("learning_resource_assignments")
    op.drop_index("ix_learning_enrolments_course_status", table_name="learning_course_enrolments")
    op.drop_index("ix_learning_enrolments_student_status", table_name="learning_course_enrolments")
    op.drop_table("learning_course_enrolments")
    op.drop_index("ix_learning_resources_topic", table_name="learning_resources")
    op.drop_index("ix_learning_resources_type_archived", table_name="learning_resources")
    op.drop_table("learning_resources")
