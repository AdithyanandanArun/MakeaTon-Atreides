"""Own the synchronous engine and request-scoped database sessions.

Creating the engine does not connect. Services own commit boundaries; sessions
roll back unfinished work and close on request exit. Startup never creates tables.
"""
from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.modules.audit.service import audit_operations_flush

engine = create_engine(
    get_settings().database_url, pool_pre_ping=True,
    connect_args={"connect_timeout": 3},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
event.listen(SessionLocal, "after_flush", audit_operations_flush)


def get_db() -> Iterator[Session]:
    """Yield an isolated session; never implicitly commit business operations."""
    with SessionLocal() as session:
        try:
            yield session
        except Exception:
            session.rollback()
            raise
