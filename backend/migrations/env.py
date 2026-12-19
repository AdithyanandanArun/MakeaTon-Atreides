"""Connect Alembic to shared settings and metadata without creating domain tables.

Import agreed domain models here before autogeneration. Migration commands are
manual; application startup never upgrades a shared database.
"""
from alembic import context
from sqlalchemy import create_engine, pool

from app.core.config import get_settings
from app.core.http_policy import AuthBudget  # noqa: F401
from app.db.base import Base
from app.modules.identity import models as identity_models  # noqa: F401

from app.modules.audit import models as audit_models  # noqa: F401
from app.modules.documents import models as document_models  # noqa: F401
from app.modules.licensing import models as licence_models  # noqa: F401
from app.modules.students import models as student_models  # noqa: F401

from app.modules.billing import models as billing_models  # noqa: F401
from app.modules.courses import models as courses_models  # noqa: F401
from app.modules.enquiries import models as enquiries_models  # noqa: F401
from app.modules.fleet import models as fleet_models  # noqa: F401
from app.modules.instructors import models as instructors_models  # noqa: F401
from app.modules.reports import models as reports_models  # noqa: F401
from app.modules.reports import attendance  # noqa: F401
from app.modules.routes import models as routes_models  # noqa: F401
from app.modules.scheduling import models as scheduling_models  # noqa: F401
from app.modules.scheduling import special as scheduling_special_models  # noqa: F401
from app.modules.assessments import models as assessments_models  # noqa: F401
from app.modules.dashboard import models as dashboard_models  # noqa: F401
from app.modules.learning import models as learning_models  # noqa: F401
from app.modules.automation import models as automation_models  # noqa: F401
from app.modules.notifications import models as notifications_models  # noqa: F401
from app.modules.fleet import logbook  # noqa: F401

import app.modules.notifications.jobs  # noqa: F401
import app.modules.scheduling.policy  # noqa: F401
import app.modules.scheduling.physical  # noqa: F401
import app.modules.billing.gateway  # noqa: F401
import app.modules.recovery.models  # noqa: F401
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
