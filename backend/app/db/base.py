"""Provide shared SQLAlchemy metadata for all domain models and Alembic.

Domain owners subclass Base. Import their models in migrations/env.py when the
schema is agreed; the framework intentionally creates no business tables.
"""
from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Name constraints consistently so future migrations can alter them safely."""

    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_name)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    })
