"""Add immutable course terms and purchased enrolment snapshots."""

from alembic import op
import sqlalchemy as sa

revision = "v2_courses"
down_revision = "0007_booking_preferences"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "course_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("course_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("category", sa.String(length=24), nullable=False),
        sa.Column("price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("pricing_unit", sa.String(length=16), nullable=False),
        sa.Column("duration_days", sa.Integer(), nullable=False),
        sa.Column("lesson_count", sa.Integer(), nullable=False),
        sa.Column("vehicle_categories", sa.JSON(), nullable=False),
        sa.Column("lesson_types", sa.JSON(), nullable=False),
        sa.Column("included_services", sa.JSON(), nullable=False),
        sa.Column("theory_components", sa.JSON(), nullable=False),
        sa.Column("simulator_sessions", sa.Integer(), nullable=False),
        sa.Column("prerequisites", sa.JSON(), nullable=False),
        sa.Column("curriculum_items", sa.JSON(), nullable=False),
        sa.Column("curriculum", sa.String(), nullable=False),
        sa.Column("requirements", sa.String(), nullable=False),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint("version > 0", name=op.f("ck_course_versions_version_positive")),
        sa.CheckConstraint("price >= 0", name=op.f("ck_course_versions_price_nonnegative")),
        sa.CheckConstraint(
            "pricing_unit IN ('package', 'per_lesson')",
            name=op.f("ck_course_versions_pricing_unit_valid"),
        ),
        sa.CheckConstraint("duration_days > 0", name=op.f("ck_course_versions_duration_positive")),
        sa.CheckConstraint("lesson_count >= 0", name=op.f("ck_course_versions_lesson_count_nonnegative")),
        sa.CheckConstraint(
            "simulator_sessions >= 0",
            name=op.f("ck_course_versions_simulator_sessions_nonnegative"),
        ),
        sa.ForeignKeyConstraint(
            ["course_id"], ["courses.id"], ondelete="RESTRICT",
            name=op.f("fk_course_versions_course_id_courses"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"], ["operations_accounts.id"], ondelete="SET NULL",
            name=op.f("fk_course_versions_created_by_id_operations_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_course_versions")),
        sa.UniqueConstraint(
            "course_id", "version", name=op.f("uq_course_versions_course_version")
        ),
    )
    op.create_table(
        "course_enrolments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("student_id", sa.Integer(), nullable=False),
        sa.Column("course_id", sa.Integer(), nullable=False),
        sa.Column("course_version_id", sa.Integer(), nullable=False),
        sa.Column("vehicle_categories", sa.JSON(), nullable=False),
        sa.Column("purchased_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("purchased_terms", sa.JSON(), nullable=False),
        sa.Column("credits_total", sa.JSON(), nullable=False),
        sa.Column("credits_remaining", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column(
            "purchased_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "purchased_price >= 0", name=op.f("ck_course_enrolments_purchased_price_nonnegative")
        ),
        sa.CheckConstraint(
            "status IN ('active', 'completed', 'cancelled')",
            name=op.f("ck_course_enrolments_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["student_id"], ["students.id"], ondelete="RESTRICT",
            name=op.f("fk_course_enrolments_student_id_students"),
        ),
        sa.ForeignKeyConstraint(
            ["course_id"], ["courses.id"], ondelete="RESTRICT",
            name=op.f("fk_course_enrolments_course_id_courses"),
        ),
        sa.ForeignKeyConstraint(
            ["course_version_id"], ["course_versions.id"], ondelete="RESTRICT",
            name=op.f("fk_course_enrolments_course_version_id_course_versions"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"], ["operations_accounts.id"], ondelete="SET NULL",
            name=op.f("fk_course_enrolments_created_by_id_operations_accounts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_course_enrolments")),
    )
    op.create_index(
        "ix_course_enrolments_student_status",
        "course_enrolments",
        ["student_id", "status"],
        unique=False,
    )
    op.create_index(
        "ix_course_enrolments_course_version",
        "course_enrolments",
        ["course_id", "course_version_id"],
        unique=False,
    )

    # Preserve the terms of every catalogue item that existed before versioning.
    connection = op.get_bind()
    existing_courses = connection.execute(
        sa.text(
            "SELECT id, name, category, price, duration_days, lesson_count, curriculum, requirements "
            "FROM courses ORDER BY id"
        )
    ).mappings()
    versions = sa.table(
        "course_versions",
        sa.column("course_id", sa.Integer()),
        sa.column("version", sa.Integer()),
        sa.column("name", sa.String()),
        sa.column("category", sa.String()),
        sa.column("price", sa.Numeric(12, 2)),
        sa.column("pricing_unit", sa.String(16)),
        sa.column("duration_days", sa.Integer()),
        sa.column("lesson_count", sa.Integer()),
        sa.column("vehicle_categories", sa.JSON()),
        sa.column("lesson_types", sa.JSON()),
        sa.column("included_services", sa.JSON()),
        sa.column("theory_components", sa.JSON()),
        sa.column("simulator_sessions", sa.Integer()),
        sa.column("prerequisites", sa.JSON()),
        sa.column("curriculum_items", sa.JSON()),
        sa.column("curriculum", sa.String()),
        sa.column("requirements", sa.String()),
    )
    for row in existing_courses:
        if row["category"] in ("combined", "both"):
            categories = ["two_wheeler", "four_wheeler"]
        elif row["category"] == "two_wheeler":
            categories = ["two_wheeler"]
        else:
            categories = ["four_wheeler"]
        lesson_count = max(0, row["lesson_count"])
        lessons = ([{
            "type": "practical",
            "count": lesson_count,
            "duration_minutes": 30 if categories == ["two_wheeler"] else 45,
            "vehicle_category": None,
        }] if lesson_count else [])
        connection.execute(versions.insert().values(
            course_id=row["id"],
            version=1,
            name=row["name"],
            category=row["category"],
            price=row["price"],
            pricing_unit="package",
            duration_days=max(1, row["duration_days"]),
            lesson_count=lesson_count,
            vehicle_categories=categories,
            lesson_types=lessons,
            included_services=[],
            theory_components=[],
            simulator_sessions=0,
            prerequisites=[],
            curriculum_items=[],
            curriculum=row["curriculum"],
            requirements=row["requirements"],
        ))

    # Seed the four packages from the original brief when no catalogue entry
    # with that name already exists. Thirty days is the initial configurable
    # course duration because the brief does not specify an expiry window.
    seed_catalog = [
        {
            "name": "Two-Wheeler", "category": "two_wheeler", "price": 3500,
            "duration_days": 30, "lesson_count": 10,
            "curriculum": "Scooter training and road-sign class",
            "requirements": "", "additional": False,
            "vehicle_categories": ["two_wheeler"],
            "lesson_types": [{"type": "practical", "count": 10, "duration_minutes": 30, "vehicle_category": "two_wheeler"}],
            "included_services": ["Scooter training", "Road-sign class"],
            "theory_components": ["Road-sign class"], "simulator_sessions": 0,
            "prerequisites": [], "curriculum_items": [], "pricing_unit": "package",
        },
        {
            "name": "Car Learner", "category": "four_wheeler", "price": 7500,
            "duration_days": 30, "lesson_count": 20,
            "curriculum": "Car practical training and theory classes",
            "requirements": "", "additional": False,
            "vehicle_categories": ["four_wheeler"],
            "lesson_types": [{"type": "practical", "count": 20, "duration_minutes": 45, "vehicle_category": "four_wheeler"}],
            "included_services": ["Dual-control car", "Home pickup", "Theory classes", "4 simulator sessions"],
            "theory_components": ["Theory classes"], "simulator_sessions": 4,
            "prerequisites": [], "curriculum_items": [], "pricing_unit": "package",
        },
        {
            "name": "Car + Licence", "category": "four_wheeler", "price": 10500,
            "duration_days": 30, "lesson_count": 20,
            "curriculum": "Car practical training, theory and licence assistance",
            "requirements": "", "additional": False,
            "vehicle_categories": ["four_wheeler"],
            "lesson_types": [{"type": "practical", "count": 20, "duration_minutes": 45, "vehicle_category": "four_wheeler"}],
            "included_services": ["Dual-control car", "Home pickup", "Theory classes", "4 simulator sessions", "Licence forms assistance", "RTO test booking", "School car on test day"],
            "theory_components": ["Theory classes"], "simulator_sessions": 4,
            "prerequisites": [], "curriculum_items": [], "pricing_unit": "package",
        },
        {
            "name": "Refresher", "category": "four_wheeler", "price": 700,
            "duration_days": 30, "lesson_count": 1,
            "curriculum": "Refresher practical lesson for existing licence holders",
            "requirements": "Existing valid driving licence", "additional": True,
            "vehicle_categories": ["four_wheeler"],
            "lesson_types": [{"type": "practical", "count": 1, "duration_minutes": 60, "vehicle_category": "four_wheeler"}],
            "included_services": ["One refresher lesson"], "theory_components": [],
            "simulator_sessions": 0, "prerequisites": ["valid_driving_licence"],
            "curriculum_items": [], "pricing_unit": "per_lesson",
        },
    ]
    for seed in seed_catalog:
        existing_id = connection.execute(
            sa.text("SELECT id FROM courses WHERE name = :name ORDER BY id LIMIT 1"),
            {"name": seed["name"]},
        ).scalar()
        if existing_id is not None:
            continue
        course_id = connection.execute(
            sa.text(
                "INSERT INTO courses (name, category, price, duration_days, lesson_count, "
                "curriculum, requirements, additional, active) "
                "VALUES (:name, :category, :price, :duration_days, :lesson_count, "
                ":curriculum, :requirements, :additional, true) RETURNING id"
            ),
            seed,
        ).scalar_one()
        version_values = dict(seed)
        version_values.pop("additional")
        version_values.update(course_id=course_id, version=1)
        connection.execute(versions.insert().values(**version_values))


def downgrade():
    op.drop_index("ix_course_enrolments_course_version", table_name="course_enrolments")
    op.drop_index("ix_course_enrolments_student_status", table_name="course_enrolments")
    op.drop_table("course_enrolments")
    op.drop_table("course_versions")
