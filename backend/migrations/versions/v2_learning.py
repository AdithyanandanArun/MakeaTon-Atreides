"""Preserve paper versions, session assignments and renewable application history."""
import sqlalchemy as sa
from alembic import op

revision = "v2_learning"
down_revision = "0007_booking_preferences"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("learning_resources", sa.Column("exam_id", sa.String(36),
                                               sa.ForeignKey("learning_exams.id")))
    op.create_unique_constraint("uq_learning_resources_exam_id", "learning_resources", ["exam_id"])
    op.add_column("learning_exam_attempts", sa.Column("question_snapshot", sa.JSON()))
    # V1 stored no question history. Freeze the last available version at upgrade.
    op.execute("""
        UPDATE learning_exam_attempts a SET question_snapshot = paper.questions
        FROM (
            SELECT eq.exam_id, json_agg(json_build_object(
                'question_id', q.id, 'question_type', q.question_type, 'prompt', q.prompt,
                'options', q.options, 'correct_option_index', q.correct_option_index,
                'topic', q.topic, 'road_sign_code', q.road_sign_code,
                'road_sign_image_url', q.road_sign_image_url, 'explanation', q.explanation
            ) ORDER BY eq.position) AS questions
            FROM learning_exam_questions eq JOIN learning_questions q ON q.id = eq.question_id
            GROUP BY eq.exam_id
        ) paper WHERE paper.exam_id = a.exam_id
    """)
    op.add_column("learning_resource_assignments", sa.Column("booking_ids", sa.JSON()))
    op.drop_constraint("uq_licence_applications_student_id", "licence_applications", type_="unique")
    op.create_index("uq_current_application", "licence_applications", ["student_id", "category", "kind"],
                    unique=True, postgresql_where=sa.text("status <> 'expired'"))
    op.create_index("ix_licence_test_attempts_starts_at", "licence_test_attempts", ["starts_at"])
    op.create_index("ix_issued_licences_valid_until", "issued_licences", ["valid_until"])
    op.add_column("licence_applications", sa.Column("responsible_id", sa.Uuid(), sa.ForeignKey("accounts.id")))


def downgrade():
    # Refuse a lossy downgrade if a learner already has renewal history.
    op.create_unique_constraint("uq_licence_applications_student_id", "licence_applications",
                                ["student_id", "category", "kind"])
    op.drop_index("uq_current_application", table_name="licence_applications")
    op.drop_index("ix_licence_test_attempts_starts_at", table_name="licence_test_attempts")
    op.drop_index("ix_issued_licences_valid_until", table_name="issued_licences")
    op.drop_column("licence_applications", "responsible_id")
    op.drop_column("learning_resource_assignments", "booking_ids")
    op.drop_column("learning_resources", "exam_id")
    op.drop_column("learning_exam_attempts", "question_snapshot")
