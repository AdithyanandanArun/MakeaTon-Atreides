"""Backward-compatible router export; new registrations import from api.py."""
from app.modules.scheduling.api import router

__all__ = ["router"]
