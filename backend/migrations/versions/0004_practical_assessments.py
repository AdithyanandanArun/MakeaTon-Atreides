"""Add 2W/4W skill rubrics, per-lesson assessments, skill ratings and driving readiness records."""
from alembic import op
import sqlalchemy as sa

revision = "0004_practical_assessments"
down_revision = "0003_learning_exams"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "skill_rubric_items",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("code", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("vehicle_category", sa.String(length=32), nullable=False),
        sa.Column("weight", sa.Float(), nullable=False, server_default="1.0"),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler')",
            name="ck_skill_rubric_items_skill_rubric_vehicle_category_valid",
        ),
        sa.CheckConstraint("weight > 0", name="ck_skill_rubric_items_skill_rubric_weight_positive"),
        sa.PrimaryKeyConstraint("id", name="pk_skill_rubric_items"),
        sa.UniqueConstraint("code", name="uq_skill_rubric_items_code"),
    )
    op.create_index(
        "ix_skill_rubric_category_order",
        "skill_rubric_items",
        ["vehicle_category", "display_order"],
    )

    op.create_table(
        "lesson_assessments",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("lesson_id", sa.String(length=64), nullable=False),
        sa.Column("lesson_status", sa.String(length=24), nullable=False, server_default="completed"),
        sa.Column("student_id", sa.String(length=64), nullable=False),
        sa.Column("instructor_id", sa.String(length=64), nullable=False),
        sa.Column("instructor_name", sa.String(length=150), nullable=True),
        sa.Column("vehicle_category", sa.String(length=32), nullable=False),
        sa.Column("lesson_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("objectives", sa.Text(), nullable=False),
        sa.Column("weaknesses", sa.JSON(), nullable=False),
        sa.Column("feedback", sa.Text(), nullable=False),
        sa.Column("next_lesson_focus", sa.Text(), nullable=False, server_default=""),
        sa.Column(
            "test_recommendation",
            sa.String(length=32),
            nullable=False,
            server_default="needs_more_practice",
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "lesson_status = 'completed'",
            name="ck_lesson_assessments_lesson_assessment_requires_completed_lesson",
        ),
        sa.CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler')",
            name="ck_lesson_assessments_lesson_assessment_vehicle_category_valid",
        ),
        sa.CheckConstraint(
            "test_recommendation IN ('not_ready', 'needs_more_practice', 'recommended_for_test')",
            name="ck_lesson_assessments_lesson_assessment_recommendation_valid",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_lesson_assessments"),
        sa.UniqueConstraint("lesson_id", "student_id", name="uq_lesson_assessment_lesson_student"),
    )
    op.create_index(
        "ix_lesson_assessments_student_date", "lesson_assessments", ["student_id", "lesson_date"]
    )
    op.create_index("ix_lesson_assessments_instructor", "lesson_assessments", ["instructor_id"])

    op.create_table(
        "lesson_skill_ratings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("assessment_id", sa.String(length=36), nullable=False),
        sa.Column("rubric_item_id", sa.String(length=36), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "score >= 1 AND score <= 5",
            name="ck_lesson_skill_ratings_lesson_skill_rating_score_range",
        ),
        sa.ForeignKeyConstraint(
            ["assessment_id"],
            ["lesson_assessments.id"],
            name="fk_lesson_skill_ratings_assessment_id_lesson_assessments",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["rubric_item_id"],
            ["skill_rubric_items.id"],
            name="fk_lesson_skill_ratings_rubric_item_id_skill_rubric_items",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_lesson_skill_ratings"),
        sa.UniqueConstraint("assessment_id", "rubric_item_id", name="uq_lesson_skill_rating_pair"),
    )
    op.create_index("ix_lesson_skill_ratings_assessment", "lesson_skill_ratings", ["assessment_id"])

    op.create_table(
        "driving_readiness_records",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("student_id", sa.String(length=64), nullable=False),
        sa.Column("vehicle_category", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("recommended_by", sa.String(length=64), nullable=False),
        sa.Column("recommended_by_name", sa.String(length=150), nullable=True),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("mastery_snapshot_pct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("source_assessment_id", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler')",
            name="ck_driving_readiness_records_driving_readiness_vehicle_category_valid",
        ),
        sa.CheckConstraint(
            "status IN ('not_ready', 'in_review', 'ready_for_test', 'deferred')",
            name="ck_driving_readiness_records_driving_readiness_status_valid",
        ),
        sa.ForeignKeyConstraint(
            ["source_assessment_id"],
            ["lesson_assessments.id"],
            name="fk_readiness_source_assessment",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_driving_readiness_records"),
    )
    op.create_index(
        "ix_driving_readiness_student_cat_created",
        "driving_readiness_records",
        ["student_id", "vehicle_category", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_driving_readiness_student_cat_created", table_name="driving_readiness_records")
    op.drop_table("driving_readiness_records")
    op.drop_index("ix_lesson_skill_ratings_assessment", table_name="lesson_skill_ratings")
    op.drop_table("lesson_skill_ratings")
    op.drop_index("ix_lesson_assessments_instructor", table_name="lesson_assessments")
    op.drop_index("ix_lesson_assessments_student_date", table_name="lesson_assessments")
    op.drop_table("lesson_assessments")
    op.drop_index("ix_skill_rubric_category_order", table_name="skill_rubric_items")
    op.drop_table("skill_rubric_items")
