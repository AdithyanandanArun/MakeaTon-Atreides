"""Exercise the additive catalogue revision against an isolated SQLite database."""
import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text


def test_catalogue_migration_preserves_existing_course_and_seeds_missing():
    engine = create_engine('sqlite://')
    path = Path(__file__).resolve().parents[1] / 'migrations/versions/v3_catalogue.py'
    spec = importlib.util.spec_from_file_location('catalogue_migration', path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE billing_settings (id INTEGER PRIMARY KEY)'))
        conn.execute(text('INSERT INTO billing_settings (id) VALUES (1)'))
        conn.execute(text('CREATE TABLE courses (id INTEGER PRIMARY KEY, name TEXT, category TEXT, price NUMERIC, duration_days INTEGER, lesson_count INTEGER, curriculum TEXT, requirements TEXT, additional BOOLEAN, active BOOLEAN)'))
        conn.execute(text("INSERT INTO courses VALUES (1, 'Two-Wheeler', 'two_wheeler', 9999, 42, 5, 'Edited', '', 0, 1)"))
        conn.execute(text('CREATE TABLE course_versions (id INTEGER PRIMARY KEY, course_id INTEGER, version INTEGER, name TEXT, category TEXT, price NUMERIC, pricing_unit TEXT, duration_days INTEGER, lesson_count INTEGER, vehicle_categories JSON, lesson_types JSON, included_services JSON, theory_components JSON, simulator_sessions INTEGER, prerequisites JSON, curriculum_items JSON, curriculum TEXT, requirements TEXT)'))
        conn.execute(text("INSERT INTO course_versions (id, course_id, version, name, price) VALUES (1, 1, 1, 'Edited', 9999)"))
        migration.op = Operations(MigrationContext.configure(conn))
        migration.upgrade()
        assert conn.execute(text('SELECT price, curriculum FROM courses WHERE id=1')).one() == (9999, 'Edited')
        assert conn.execute(text('SELECT name, price FROM course_versions WHERE id=1')).one() == ('Edited', 9999)
        assert conn.execute(text('SELECT count(*) FROM courses')).scalar_one() == 4
        assert conn.execute(text('SELECT extra_lesson_price FROM billing_settings')).scalar_one() == 450
        assert conn.execute(text("SELECT price FROM courses WHERE name='Refresher'")).scalar_one() == 700
        assert conn.execute(text("SELECT simulator_sessions FROM course_versions WHERE name='Car Learner'")).scalar_one() == 4
    engine.dispose()
