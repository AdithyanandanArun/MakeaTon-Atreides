"""Add question bank, timed exams, exam attempts and graded answers tables."""
from alembic import op
import sqlalchemy as sa

revision = "0003_learning_exams"
down_revision = "0002_learning_resources"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "learning_questions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("question_type", sa.String(length=24), nullable=False, server_default="mcq"),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("options", sa.JSON(), nullable=False),
        sa.Column("correct_option_index", sa.Integer(), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("topic", sa.String(length=100), nullable=False, server_default="general"),
        sa.Column("vehicle_category", sa.String(length=32), nullable=False, server_default="both"),
        sa.Column("difficulty", sa.String(length=16), nullable=False, server_default="medium"),
        sa.Column("road_sign_code", sa.String(length=64), nullable=True),
        sa.Column("road_sign_image_url", sa.String(length=500), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "question_type IN ('mcq', 'road_sign')",
            name="ck_learning_questions_learning_question_type_valid",
        ),
        sa.CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler', 'both')",
            name="ck_learning_questions_learning_question_vehicle_category_valid",
        ),
        sa.CheckConstraint(
            "difficulty IN ('easy', 'medium', 'hard')",
            name="ck_learning_questions_learning_question_difficulty_valid",
        ),
        sa.CheckConstraint(
            "correct_option_index >= 0",
            name="ck_learning_questions_learning_question_correct_idx_nonneg",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_learning_questions"),
    )
    op.create_index("ix_learning_questions_topic_active", "learning_questions", ["topic", "is_active"])
    op.create_index("ix_learning_questions_type", "learning_questions", ["question_type"])

    op.create_table(
        "learning_exams",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("exam_type", sa.String(length=32), nullable=False),
        sa.Column("vehicle_category", sa.String(length=32), nullable=False, server_default="both"),
        sa.Column("time_limit_minutes", sa.Integer(), nullable=False, server_default="15"),
        sa.Column("pass_score_pct", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "exam_type IN ('road_sign_quiz', 'practice_exam', 'll_mock_test')",
            name="ck_learning_exams_learning_exam_type_valid",
        ),
        sa.CheckConstraint(
            "vehicle_category IN ('two_wheeler', 'four_wheeler', 'both')",
            name="ck_learning_exams_learning_exam_vehicle_category_valid",
        ),
        sa.CheckConstraint(
            "time_limit_minutes >= 1",
            name="ck_learning_exams_learning_exam_time_limit_positive",
        ),
        sa.CheckConstraint(
            "pass_score_pct >= 1 AND pass_score_pct <= 100",
            name="ck_learning_exams_learning_exam_pass_score_range",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_learning_exams"),
    )
    op.create_index("ix_learning_exams_type_archived", "learning_exams", ["exam_type", "is_archived"])

    op.create_table(
        "learning_exam_questions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("exam_id", sa.String(length=36), nullable=False),
        sa.Column("question_id", sa.String(length=36), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "position >= 1",
            name="ck_learning_exam_questions_learning_exam_question_position_positive",
        ),
        sa.ForeignKeyConstraint(
            ["exam_id"],
            ["learning_exams.id"],
            name="fk_learning_exam_questions_exam_id_learning_exams",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["question_id"],
            ["learning_questions.id"],
            name="fk_learning_exam_questions_question_id_learning_questions",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_learning_exam_questions"),
        sa.UniqueConstraint("exam_id", "question_id", name="uq_learning_exam_question_pair"),
        sa.UniqueConstraint("exam_id", "position", name="uq_learning_exam_question_position"),
    )
    op.create_index("ix_learning_exam_questions_exam_id", "learning_exam_questions", ["exam_id"])

    op.create_table(
        "learning_exam_attempts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("exam_id", sa.String(length=36), nullable=False),
        sa.Column("student_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="in_progress"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("total_questions", sa.Integer(), nullable=False),
        sa.Column("correct_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("score_pct", sa.Float(), nullable=False, server_default="0"),
        sa.Column("passed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.CheckConstraint(
            "status IN ('in_progress', 'submitted', 'timed_out')",
            name="ck_learning_exam_attempts_learning_exam_attempt_status_valid",
        ),
        sa.CheckConstraint(
            "total_questions >= 1",
            name="ck_learning_exam_attempts_learning_exam_attempt_total_positive",
        ),
        sa.CheckConstraint(
            "correct_count >= 0",
            name="ck_learning_exam_attempts_learning_exam_attempt_correct_nonneg",
        ),
        sa.ForeignKeyConstraint(
            ["exam_id"],
            ["learning_exams.id"],
            name="fk_learning_exam_attempts_exam_id_learning_exams",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_learning_exam_attempts"),
    )
    op.create_index(
        "ix_learning_attempts_student_started", "learning_exam_attempts", ["student_id", "started_at"]
    )
    op.create_index(
        "ix_learning_attempts_exam_student", "learning_exam_attempts", ["exam_id", "student_id"]
    )

    op.create_table(
        "learning_exam_answers",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("attempt_id", sa.String(length=36), nullable=False),
        sa.Column("question_id", sa.String(length=36), nullable=False),
        sa.Column("selected_option_index", sa.Integer(), nullable=True),
        sa.Column("is_correct", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("topic", sa.String(length=100), nullable=False),
        sa.ForeignKeyConstraint(
            ["attempt_id"],
            ["learning_exam_attempts.id"],
            name="fk_learning_exam_answers_attempt_id_learning_exam_attempts",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["question_id"],
            ["learning_questions.id"],
            name="fk_learning_exam_answers_question_id_learning_questions",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_learning_exam_answers"),
        sa.UniqueConstraint("attempt_id", "question_id", name="uq_learning_exam_answer_attempt_q"),
    )
    op.create_index("ix_learning_answers_attempt_id", "learning_exam_answers", ["attempt_id"])
    op.create_index("ix_learning_answers_topic", "learning_exam_answers", ["topic"])


def downgrade() -> None:
    op.drop_index("ix_learning_answers_topic", table_name="learning_exam_answers")
    op.drop_index("ix_learning_answers_attempt_id", table_name="learning_exam_answers")
    op.drop_table("learning_exam_answers")
    op.drop_index("ix_learning_attempts_exam_student", table_name="learning_exam_attempts")
    op.drop_index("ix_learning_attempts_student_started", table_name="learning_exam_attempts")
    op.drop_table("learning_exam_attempts")
    op.drop_index("ix_learning_exam_questions_exam_id", table_name="learning_exam_questions")
    op.drop_table("learning_exam_questions")
    op.drop_index("ix_learning_exams_type_archived", table_name="learning_exams")
    op.drop_table("learning_exams")
    op.drop_index("ix_learning_questions_type", table_name="learning_questions")
    op.drop_index("ix_learning_questions_topic_active", table_name="learning_questions")
    op.drop_table("learning_questions")
