"""Connect Alembic to shared settings and metadata without creating domain tables.

Import agreed domain models here before autogeneration. Migration commands are
manual; application startup never upgrades a shared database.
"""
from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import get_settings
from app.db.base import Base
from app.modules.identity import models as identity
from app.modules.students import models as students
from app.modules.instructors import models as instructors
from app.modules.courses import models as courses
from app.modules.routes import models as routes
from app.modules.billing import models as billing
from app.modules.enquiries import models as enquiries
from app.modules.scheduling import models as scheduling
from app.modules.fleet import models as fleet
from app.modules.fleet import logbook
from app.modules.reports import models as reports

config = context.config
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Render SQL without connecting to PostgreSQL."""
    context.configure(url=get_settings().database_url, target_metadata=target_metadata,
                      literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Use an isolated connection for explicitly requested migration operations."""
    engine = create_engine(get_settings().database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
