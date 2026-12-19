"""Add missing catalogue defaults and a configurable extra-lesson price."""
from alembic import op
import sqlalchemy as sa

revision = "v3_catalogue"
down_revision = "v2_assurance"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("billing_settings", sa.Column("extra_lesson_price", sa.Numeric(12, 2), nullable=False, server_default="450.00"))
    connection = op.get_bind()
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
    # Catalogue rows can have purchases; never delete them on downgrade.
    op.drop_column("billing_settings", "extra_lesson_price")
