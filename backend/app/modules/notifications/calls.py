"""Consent and manual call handoff. Private changes stay in the owning APIs."""
import re
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.dependencies import DatabaseSession
from app.api.learning import STAFF_ROLES, CurrentUser, UserRole
from app.modules.enquiries.models import Enquiry
from app.modules.identity.models import OperationsAccount
from app.modules.scheduling.models import Booking
from app.modules.students.models import Student

from .models import Call, Preference

router = APIRouter()


class Preferences(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")
    lesson_reminders: bool = True
    whatsapp: bool = False


class ScheduleCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    student_id: int | None = Field(default=None, gt=0)
    enquiry_id: int | None = Field(default=None, gt=0)
    booking_id: int | None = Field(default=None, gt=0)
    purpose: Literal["callback", "confirmation", "availability", "reschedule", "reminder", "enquiry"]
    scheduled_at: AwareDatetime | None = None


class CloseCall(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    status: Literal["completed", "failed", "cancelled"]
    outcome: str = Field(min_length=2, max_length=500)


@router.get("/preferences", response_model=Preferences)
def read_preferences(db: DatabaseSession, actor: CurrentUser):
    return db.get(Preference, int(actor.user_id)) or Preferences()


@router.put("/preferences", response_model=Preferences)
def set_preferences(data: Preferences, db: DatabaseSession, actor: CurrentUser):
    db.merge(Preference(user_id=int(actor.user_id), **data.model_dump()))
    db.commit()
    return data


def _scope(actor):
    if actor.role == UserRole.STUDENT:
        return Call.student_id == int(actor.user_id)
    if actor.role == UserRole.INSTRUCTOR:
        return Call.student_id.in_([int(i) for i in actor.assigned_students or ()])
    if actor.role in STAFF_ROLES:
        return True
    raise HTTPException(403, "Callbacks are available to learners and staff.")


def _read(db, actor, call_id=None, offset=0, limit=100):
    query = (select(Call, OperationsAccount.name, Student.phone, Preference.whatsapp,
                    Enquiry.name, Enquiry.phone)
             .outerjoin(Student, Student.id == Call.student_id)
             .outerjoin(OperationsAccount, OperationsAccount.id == Call.student_id)
             .outerjoin(Preference, Preference.user_id == Call.student_id)
             .outerjoin(Enquiry, Enquiry.id == Call.enquiry_id)
             .where(_scope(actor)))
    if call_id:
        query = query.where(Call.id == call_id)
    query = query.order_by((Call.status == "scheduled").desc(), Call.scheduled_at, Call.id)
    results = []
    for call, name, phone, consent, lead_name, lead_phone in db.execute(query.offset(offset).limit(limit)):
        staff = actor.role in STAFF_ROLES
        number = re.sub(r"\D", "", (phone or lead_phone or "")) if staff else ""
        if len(number) == 10:
            number = "91" + number
        link = None
        if consent and 8 <= len(number) <= 15:
            link = f"https://wa.me/{number}?text=Hello%20from%20FirstGear.%20May%20we%20call%20you%3F"
        results.append({
            "id": call.id, "student_id": call.student_id, "enquiry_id": call.enquiry_id,
            "student_name": name or lead_name, "booking_id": call.booking_id, "purpose": call.purpose,
            "scheduled_at": call.scheduled_at, "status": call.status, "outcome": call.outcome if staff else None,
            "phone": ("+" + number) if 8 <= len(number) <= 15 else None, "whatsapp_url": link,
        })
    return results


@router.get("/calls")
def list_calls(db: DatabaseSession, actor: CurrentUser, offset: int = Query(0, ge=0),
               limit: int = Query(100, ge=1, le=200)):
    return _read(db, actor, offset=offset, limit=limit)


@router.post("/calls", status_code=201)
def schedule_call(data: ScheduleCall, db: DatabaseSession, actor: CurrentUser):
    _scope(actor)
    sid = data.student_id
    if actor.role == UserRole.STUDENT:
        if sid not in (None, int(actor.user_id)) or data.enquiry_id or data.purpose != "callback":
            raise HTTPException(403, "You may request a callback for yourself only.")
        sid = int(actor.user_id)
    if actor.role == UserRole.INSTRUCTOR and str(sid) not in (actor.assigned_students or ()):
        raise HTTPException(403, "This learner is not assigned to you.")
    if data.enquiry_id:
        if sid or data.booking_id or data.purpose != "enquiry":
            raise HTTPException(422, "Choose one enquiry without a learner or booking.")
        if not db.get(Enquiry, data.enquiry_id):
            raise HTTPException(404, "Enquiry not found.")
    elif not sid or not db.get(Student, sid):
        raise HTTPException(422, "Choose an existing learner.")
    if data.booking_id:
        booking = db.get(Booking, data.booking_id)
        if not booking or booking.student_id != sid or (
            actor.role == UserRole.INSTRUCTOR and booking.instructor_id != int(actor.user_id)
        ):
            raise HTTPException(404, "Booking not found for this learner.")
    call = Call(student_id=sid, enquiry_id=data.enquiry_id, booking_id=data.booking_id,
                created_by=int(actor.user_id), purpose=data.purpose,
                scheduled_at=data.scheduled_at or datetime.now(UTC))
    db.add(call)
    db.flush()
    result = _read(db, actor, call.id)[0]
    db.commit()
    return result


@router.patch("/calls/{call_id}")
def close_call(call_id: str, data: CloseCall, db: DatabaseSession, actor: CurrentUser):
    if actor.role not in STAFF_ROLES:
        raise HTTPException(403, "Only staff can record call outcomes.")
    call = db.scalar(select(Call).where(_scope(actor), Call.id == call_id).with_for_update())
    if not call:
        raise HTTPException(404, "Call not found.")
    if call.status != "scheduled":
        if call.status == data.status and call.outcome == data.outcome:
            return _read(db, actor, call.id)[0]
        raise HTTPException(409, "The call already has an outcome.")
    call.status, call.outcome = data.status, data.outcome
    call.closed_by, call.closed_at = int(actor.user_id), datetime.now(UTC)
    db.flush()
    result = _read(db, actor, call.id)[0]
    db.commit()
    return result
