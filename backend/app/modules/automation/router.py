"""Automation API: staff policy, student consent, follow-up actions and the signed provider outcome hook."""
import hashlib
import hmac
import os
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import DatabaseSession, OperationsUser
from app.modules.automation import service
from app.modules.automation.models import AutoBooking, AutoCall, AutoOutcome, AutoSetting

router = APIRouter(prefix="/automation", tags=["automation"])
STAFF = ("manager", "staff")


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: Literal["two_wheeler", "four_wheeler"]
    route_id: int = Field(gt=0)
    deadline_at: AwareDatetime
    pickup: str | None = Field(default=None, max_length=240)
    dropoff: str | None = Field(default=None, max_length=240)
    instructor_id: int | None = Field(default=None, gt=0)


class Consent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    opted_in: bool
    call_consent: bool = False


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["confirm", "cancel", "reschedule"]
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None


class Outcome(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(min_length=1, max_length=128)
    outcome: Literal["confirm", "reschedule", "human"]
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None


def _staff(user) -> None:
    if user.role not in STAFF:
        raise HTTPException(403, "Only staff can do this.")


def _setting_view(row: AutoSetting, ab: AutoBooking | None) -> dict:
    return {
        "student_id": row.student_id, "category": row.category, "route_id": row.route_id,
        "pickup": row.pickup, "dropoff": row.dropoff, "instructor_id": row.instructor_id,
        "deadline_at": row.deadline_at, "opted_in": row.opted_in, "call_consent": row.call_consent,
        "state": row.state, "reservation": _booking_view(ab) if ab else None,
    }


def _booking_view(ab: AutoBooking) -> dict:
    return {"id": ab.id, "student_id": ab.student_id, "booking_id": ab.booking_id, "status": ab.status,
            "expires_at": ab.expires_at, "needs_followup": ab.needs_followup, "followup_note": ab.followup_note}


def _latest(db, student_id: int) -> AutoBooking | None:
    return db.scalar(select(AutoBooking).where(AutoBooking.student_id == student_id)
                     .order_by(AutoBooking.id.desc()).limit(1))


@router.get("/students")
def list_students(db: DatabaseSession, user: OperationsUser):
    _staff(user)
    return [_setting_view(r, _latest(db, r.student_id))
            for r in db.scalars(select(AutoSetting).order_by(AutoSetting.student_id).limit(500))]


@router.put("/students/{student_id}")
def put_policy(student_id: int, data: Policy, db: DatabaseSession, user: OperationsUser):
    _staff(user)
    row = service.set_policy(db, user, student_id, **data.model_dump())
    view = _setting_view(row, _latest(db, student_id))
    db.commit()
    return view


@router.get("/me")
def my_setting(db: DatabaseSession, user: OperationsUser):
    if user.role != "student":
        raise HTTPException(403, "Only students have automatic booking settings.")
    row = db.get(AutoSetting, user.id)
    return _setting_view(row, _latest(db, user.id)) if row else None


@router.put("/me")
def put_consent(data: Consent, db: DatabaseSession, user: OperationsUser):
    if user.role != "student":
        raise HTTPException(403, "Only students can change their own consent.")
    view = _setting_view(service.set_consent(db, user.id, **data.model_dump()), None)
    view["reservation"] = None if (ab := _latest(db, user.id)) is None else _booking_view(ab)
    db.commit()
    return view


@router.get("/bookings")
def list_bookings(db: DatabaseSession, user: OperationsUser, followup_only: bool = False):
    query = select(AutoBooking).order_by(AutoBooking.id.desc()).limit(200)
    if user.role == "student":
        query = query.where(AutoBooking.student_id == user.id)
    elif user.role not in STAFF:
        raise HTTPException(403, "Not allowed.")
    if followup_only:
        query = query.where(AutoBooking.needs_followup, AutoBooking.status == "provisional")
    return [_booking_view(ab) for ab in db.scalars(query)]


@router.post("/bookings/{auto_booking_id}/action")
def act(auto_booking_id: int, data: Action, db: DatabaseSession, user: OperationsUser):
    ab = db.get(AutoBooking, auto_booking_id, with_for_update=True)
    if ab is None or (user.role == "student" and ab.student_id != user.id) or user.role not in (*STAFF, "student"):
        raise HTTPException(404, "Reservation not found.")
    now = datetime.now(UTC)
    if data.action == "confirm":
        service.confirm(db, ab, now)
    elif data.action == "cancel":
        service.cancel(db, ab, user, now)
    else:
        if not (data.start_at and data.end_at):
            raise HTTPException(422, "Choose a new start_at and end_at.")
        service.reschedule(db, ab, user, data.start_at, data.end_at, now)
    view = _booking_view(ab)
    db.commit()
    return view


def _verify(request: Request, body: bytes) -> None:
    secret = os.environ.get("AUTOMATION_WEBHOOK_SECRET", "")
    if not secret:
        raise HTTPException(503, "Call outcomes are not configured.")
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, request.headers.get("x-automation-signature", "")):
        raise HTTPException(401, "Invalid signature.")


@router.post("/calls/{call_id}/outcome")
async def call_outcome(call_id: int, request: Request, db: DatabaseSession):
    """Provider callback: HMAC-signed, and replaying an event_id returns the stored result."""
    body = await request.body()
    _verify(request, body)
    data = Outcome.model_validate_json(body)
    digest = hashlib.sha256(body).hexdigest()

    def replay():
        seen = db.get(AutoOutcome, data.event_id)
        if seen is None:
            return None
        if seen.request_hash != digest or seen.call_id != call_id:
            raise HTTPException(409, "event_id already used for a different outcome.")
        return seen.result

    if (stored := replay()) is not None:
        return stored
    call = db.get(AutoCall, call_id)
    if call is None:
        raise HTTPException(404, "Call not found.")
    db.get(AutoBooking, call.auto_booking_id, with_for_update=True, populate_existing=True)
    call = db.get(AutoCall, call_id, with_for_update=True, populate_existing=True)
    if (stored := replay()) is not None:  # a concurrent duplicate finished while we waited
        return stored
    result = service.record_outcome(db, call, data.outcome, datetime.now(UTC),
                                    start_at=data.start_at, end_at=data.end_at)
    db.add(AutoOutcome(event_id=data.event_id, call_id=call_id, request_hash=digest, result=result))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return replay()
    return result


class CallSchedule(BaseModel):
    scheduled_at: AwareDatetime


@router.put("/bookings/{auto_booking_id}/call")
def schedule_call(auto_booking_id: int, data: CallSchedule, db: DatabaseSession, user: OperationsUser):
    """Move the existing unsent call. Never enqueue a second dial for one booking."""
    _staff(user)
    ab = db.get(AutoBooking, auto_booking_id, with_for_update=True, populate_existing=True)
    if ab is None:
        raise HTTPException(404, "Reservation not found.")
    call = db.scalar(select(AutoCall).where(AutoCall.auto_booking_id == ab.id).with_for_update())
    setting = db.get(AutoSetting, ab.student_id, populate_existing=True)
    if not setting or not setting.opted_in or not setting.call_consent:
        raise HTTPException(409, "The learner has not consented to confirmation calls.")
    if ab.status != "provisional" or not call or call.status != "pending" or call.attempts:
        raise HTTPException(409, "Only pending, unattempted calls can be scheduled.")
    when = data.scheduled_at.astimezone(UTC)
    if not datetime.now(UTC) < when < service._utc(ab.expires_at):
        raise HTTPException(422, "Choose a future time before the confirmation deadline.")
    call.next_attempt_at = when
    result = {"call_id": call.id, "scheduled_at": when}
    db.commit()
    return result
