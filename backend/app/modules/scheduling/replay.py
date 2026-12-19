"""Transactional idempotency for booking requests."""
import hashlib
import json

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.modules.scheduling.models import BookingReplay
from app.modules.scheduling.schemas import BookingRead


def claim(db, actor_id, key, action, request):
    if key is None:
        return None, None
    if not key.strip() or len(key) > 128:
        raise HTTPException(422, "Idempotency-Key must be 1 to 128 non-blank characters.")
    payload = json.dumps([action, request.model_dump(mode="json")], sort_keys=True, separators=(",", ":"))
    fingerprint = hashlib.sha256(payload.encode()).hexdigest()
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    statement = insert(BookingReplay).values(actor_id=actor_id, request_key=key, fingerprint=fingerprint)
    result = db.execute(statement.on_conflict_do_nothing(index_elements=["actor_id", "request_key"]).returning(BookingReplay.id)).scalar_one_or_none()
    row = db.scalar(select(BookingReplay).where(BookingReplay.actor_id == actor_id, BookingReplay.request_key == key))
    if result is None:
        if row.fingerprint != fingerprint:
            raise HTTPException(409, "Idempotency-Key was already used for a different booking request.")
        if row.response is None:
            raise HTTPException(409, "Booking request is still in progress.")
        return None, row.response
    return row, None


def save(row, booking_view):
    if row is not None:
        row.response = BookingRead.model_validate(booking_view).model_dump(mode="json")
