"""Expose shared dependency aliases to routers without coupling domain modules.

Authentication dependencies belong here once their contract is agreed. No dummy
user is supplied: unimplemented protected routes must not be registered.
"""
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.db.session import get_db

DatabaseSession = Annotated[Session, Depends(get_db)]
