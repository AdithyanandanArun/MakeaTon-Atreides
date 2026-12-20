"""Auto-booking and confirmation-call rules.

Bookings, credits and changes all go through the scheduling/billing services;
nothing here edits those tables. ``tick`` commits per unit of work so one bad
student never blocks the rest.
"""
import logging
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.modules.automation.bolna import DISPATCHING, REFERENCE_PREFIX, BolnaProvider
from app.modules.automation.models import AutoBooking, AutoCall, AutoSetting
from app.modules.automation.provider import (
    CallRequest,
    HTTPSProvider,
    ProviderDisabled,
    ProviderError,
    get_provider,
)
from app.modules.identity.models import OperationsAccount as Account
from app.modules.notifications.schemas import NotificationCreate
from app.modules.notifications.service import stage_notification
from app.modules.scheduling import service as scheduling
from app.modules.scheduling.models import Booking
from app.modules.scheduling.schemas import BookingCreate, BookingReschedule
from app.modules.students.models import Student

log = logging.getLogger(__name__)

CONFIRMATION_CUTOFF = timedelta(hours=3)
MAX_ATTEMPTS = 3
RETRY_BASE = timedelta(minutes=15)  # attempt n retries after n * 15 minutes
SEARCH_DAYS = 30
BOLNA_POLL_INTERVAL = timedelta(seconds=30)
BOLNA_DISPATCH_GRACE = timedelta(minutes=2)


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _notify(db: Session, user_id: int, event: str, title: str, body: str, key: str) -> None:
    stage_notification(db, NotificationCreate(
        recipient_user_id=str(user_id), event_type=event, title=title, body=body, dedupe_key=key,
    ))


def _staff(db: Session, setting: AutoSetting) -> Account:
    """Actor for system-initiated scheduling changes: the staff member who set the policy."""
    actor = db.get(Account, setting.set_by)
    if actor is None or not actor.active or actor.role not in ("manager", "staff"):
        actor = db.scalar(select(Account).where(
            Account.active, Account.role.in_(("manager", "staff"))).order_by(Account.id).limit(1))
    if actor is None:
        raise HTTPException(409, "No active staff account can act for automation.")
    return actor


# ---- consent and staff policy -------------------------------------------------

def set_policy(db: Session, staff: Account, student_id: int, *, category: str, route_id: int,
               deadline_at: datetime, pickup: str | None = None, dropoff: str | None = None,
               instructor_id: int | None = None) -> AutoSetting:
    """Staff set the per-student deadline; saving re-arms the student for one new reservation."""
    if staff.role not in ("manager", "staff"):
        raise HTTPException(403, "Only staff can set automatic booking policy.")
    if db.get(Student, student_id) is None:
        raise HTTPException(404, "Student not found.")
    if deadline_at.tzinfo is None:
        raise HTTPException(422, "The deadline must include a timezone.")
    row = db.get(AutoSetting, student_id)
    if row is None:
        row = AutoSetting(student_id=student_id)
        db.add(row)
    row.category, row.route_id, row.pickup, row.dropoff = category, route_id, pickup, dropoff
    row.instructor_id, row.deadline_at, row.set_by, row.state = instructor_id, deadline_at, staff.id, "armed"
    db.flush()
    return row


def set_consent(db: Session, student_id: int, *, opted_in: bool, call_consent: bool) -> AutoSetting:
    """Student opt-in/out. Withdrawing call consent stops pending provider calls immediately."""
    row = db.get(AutoSetting, student_id, with_for_update=True)
    if row is None:
        raise HTTPException(404, "Staff have not enabled automatic booking for you.")
    row.opted_in, row.call_consent = opted_in, opted_in and call_consent
    if not row.call_consent:
        for call, ab in _open_calls(db, student_id):
            _fallback(db, call, ab, "The student opted out of confirmation calls.", human=False)
    db.flush()
    return row


def _open_calls(db: Session, student_id: int):
    return db.execute(
        select(AutoCall, AutoBooking).join(AutoBooking, AutoBooking.id == AutoCall.auto_booking_id)
        .where(AutoBooking.student_id == student_id, AutoBooking.status == "provisional",
               AutoCall.status.in_(("pending", "placed")))).all()


# ---- booking ------------------------------------------------------------------

def _book_one(db: Session, student_id: int, now: datetime) -> bool:
    db.scalar(select(Student.id).where(Student.id == student_id).with_for_update())  # serialises with self-booking
    row = db.get(AutoSetting, student_id, with_for_update=True, populate_existing=True)
    if row is None or row.state != "armed" or not row.opted_in:
        return False
    deadline = _utc(row.deadline_at)
    if now < deadline:
        return False
    settings = scheduling.settings_for(db)
    start_from = now + max(CONFIRMATION_CUTOFF, timedelta(minutes=settings["minimum_notice_minutes"]),
                           timedelta(hours=settings["cancellation_notice_hours"]))
    if db.scalar(select(Booking.id).where(
            Booking.student_id == student_id, Booking.kind == "practical", Booking.category == row.category,
            Booking.status == "confirmed", Booking.start_at > now).limit(1)):
        row.state = "closed"  # the student booked themselves first
        return False
    from app.modules.licensing.service import practical_eligibility

    def followup(reason: str) -> None:
        row.state = "closed"
        _notify(db, row.set_by, "lesson_booking", "Automatic booking needs follow-up",
                f"Student {student_id}: {reason}", f"auto-unmatched-{student_id}-{deadline.timestamp()}")

    if not practical_eligibility(db, student_id, row.category, on=now.astimezone(ZoneInfo(settings["timezone_name"])).date()).eligible:
        followup("The student is not eligible for a practical lesson.")
        return False
    profile = db.get(Account, student_id)
    windows = profile.preferred_windows or []
    try:
        slots = scheduling.list_availability(
            db, category=row.category, kind="practical", range_start=start_from,
            range_end=start_from + timedelta(days=SEARCH_DAYS), student_id=student_id,
            preferred_instructor_id=row.instructor_id, route_id=row.route_id, pickup=row.pickup, dropoff=row.dropoff)
    except HTTPException as exc:
        log.info("auto-book availability skipped student=%s: %s", student_id, exc.detail)
        followup(f"Availability could not be checked: {exc.detail}")
        return False
    slots = [s for s in slots if not s.preference_mismatches
             and _utc(s.start_at) > now + CONFIRMATION_CUTOFF
             and (not windows or s.preferred_time)]
    if row.instructor_id is not None:
        slots = [s for s in slots if s.instructor_id == row.instructor_id]
    if not slots:
        followup("No compatible preferred lesson slot is available.")
        return False
    slot, actor = slots[0], _staff(db, row)
    with db.begin_nested() as savepoint:
        try:
            booking = scheduling.create_booking(db, actor, BookingCreate(
                student_id=student_id, instructor_id=slot.instructor_id, vehicle_id=slot.vehicle_id,
                route_id=row.route_id, category=row.category, kind="practical", start_at=slot.start_at,
                end_at=slot.end_at, pickup=row.pickup, dropoff=row.dropoff, note="Automatic provisional booking"))
        except HTTPException as exc:
            log.info("auto-book skipped student=%s: %s", student_id, exc.detail)
            if savepoint.is_active:
                savepoint.rollback()
            followup(f"The lesson could not be reserved: {exc.detail}")
            return False
        ab = AutoBooking(student_id=student_id, booking_id=booking.id, expires_at=_utc(booking.start_at) - CONFIRMATION_CUTOFF, created_at=now)
        db.add(ab)
        db.flush()
        db.add(AutoCall(auto_booking_id=ab.id, next_attempt_at=now))
    row.state = "booked"
    _notify(db, student_id, "lesson_booking", "Provisional lesson reserved",
            f"We reserved a lesson on {booking.start_at.isoformat()}. Confirm it before 3 hours prior to the lesson or it is released.",
            f"auto-reserved-{ab.id}")
    _notify(db, row.set_by, "lesson_booking", "Follow up on provisional booking",
            f"Student {student_id} has a provisional lesson awaiting confirmation.", f"auto-followup-{ab.id}")
    ab.needs_followup = True
    db.flush()
    return True


# ---- resolution ---------------------------------------------------------------

def _close_calls(db: Session, ab: AutoBooking, status: str) -> None:
    for call in db.scalars(select(AutoCall).where(
            AutoCall.auto_booking_id == ab.id, AutoCall.status.in_(("pending", "placed")))):
        call.status = status


def confirm(db: Session, ab: AutoBooking, now: datetime) -> AutoBooking:
    if ab.status == "confirmed":
        return ab
    if ab.status != "provisional":
        raise HTTPException(409, f"This reservation is {ab.status}.")
    if now >= _utc(ab.expires_at):
        raise HTTPException(409, "The confirmation deadline has passed.")
    ab.status, ab.needs_followup, ab.resolved_at = "confirmed", False, now
    _close_calls(db, ab, "done")
    _notify(db, ab.student_id, "lesson_booking", "Lesson confirmed", "Your lesson is confirmed.", f"auto-confirmed-{ab.id}")
    db.flush()
    return ab


def cancel(db: Session, ab: AutoBooking, actor: Account, now: datetime, *, status: str = "cancelled") -> AutoBooking:
    if ab.status in ("cancelled", "expired"):
        return ab
    if status != "expired" and ab.status == "provisional" and now >= _utc(ab.expires_at):
        _expire(db, ab, now)
        return ab
    booking = db.get(Booking, ab.booking_id, with_for_update=True)
    if booking.status == "confirmed":
        scheduling.cancel_booking(db, booking, actor)  # normal path: releases the credit
    ab.status, ab.needs_followup, ab.resolved_at = status, False, now
    _close_calls(db, ab, "cancelled")
    db.flush()
    return ab


def reschedule(db: Session, ab: AutoBooking, actor: Account, start_at: datetime, end_at: datetime,
               now: datetime) -> AutoBooking:
    """Move through the normal scheduling API; a student-chosen time counts as confirmation."""
    if ab.status != "provisional" or now >= _utc(ab.expires_at):
        raise HTTPException(409, "Only an unexpired provisional reservation can be rescheduled.")
    booking = db.get(Booking, ab.booking_id, with_for_update=True)
    scheduling.reschedule_booking(db, booking, actor, BookingReschedule(start_at=start_at, end_at=end_at))
    return confirm(db, ab, now)


def _fallback(db: Session, call: AutoCall, ab: AutoBooking, reason: str, *, human: bool) -> None:
    """In-app prompt always; a staff callback only when the student consented to calls."""
    call.status, call.last_error = "fallback", reason[:255]
    ab.needs_followup, ab.followup_note = True, reason[:500]
    _notify(db, ab.student_id, "lesson_reminder", "Please confirm your lesson in the app",
            "We could not confirm your provisional lesson by phone. Confirm or change it in the app.",
            f"auto-inapp-{ab.id}")
    setting = db.get(AutoSetting, ab.student_id)
    if human and setting and setting.call_consent:
        from app.modules.notifications.models import Call

        staff = _staff(db, setting)
        key = f"auto-{call.id}"
        if db.scalar(select(Call.id).filter_by(created_by=staff.id, idempotency_key=key)) is None:
            db.add(Call(student_id=ab.student_id, booking_id=ab.booking_id, created_by=staff.id,
                        purpose="confirmation", scheduled_at=datetime.now(UTC), idempotency_key=key))
    db.flush()


def record_outcome(db: Session, call: AutoCall, outcome: str, now: datetime, *,
                   start_at: datetime | None = None, end_at: datetime | None = None) -> dict:
    ab = db.get(AutoBooking, call.auto_booking_id, with_for_update=True)
    if outcome == "confirm":
        confirm(db, ab, now)
    elif outcome == "reschedule" and start_at and end_at:
        reschedule(db, ab, _staff(db, db.get(AutoSetting, ab.student_id)), start_at, end_at, now)
    else:  # "human", or a reschedule request without a usable time
        if ab.status != "provisional":
            raise HTTPException(409, f"This reservation is {ab.status}.")
        _fallback(db, call, ab, "Call outcome needs staff follow-up.", human=True)
    return {"status": ab.status, "booking_id": ab.booking_id, "needs_followup": ab.needs_followup}


# ---- worker -------------------------------------------------------------------

def _expire(db: Session, ab: AutoBooking, now: datetime) -> None:
    setting = db.get(AutoSetting, ab.student_id)
    cancel(db, ab, _staff(db, setting), now, status="expired")
    if setting:
        setting.state = "expired"
        _notify(db, setting.set_by, "lesson_cancellation", "Provisional booking expired",
                f"Student {ab.student_id} did not confirm; the lesson and credit were released.", f"auto-expired-staff-{ab.id}")
    _notify(db, ab.student_id, "lesson_cancellation", "Provisional lesson released",
            "The confirmation deadline passed, so the lesson was released and your credit returned.",
            f"auto-expired-{ab.id}")


def _place_bolna(db: Session, call: AutoCall, ab: AutoBooking, now: datetime,
                 provider: BolnaProvider, request: CallRequest) -> None:
    provider.validate_recipient(request.phone)
    call.attempts += 1
    call.status, call.provider_ref = "placed", DISPATCHING
    call.next_attempt_at = now + BOLNA_DISPATCH_GRACE
    # Bolna doesn't promise deduplication for call creation. Reserve the attempt before sending it.
    booking_id, call_id = ab.id, call.id
    db.commit()
    ab = db.get(AutoBooking, booking_id, with_for_update=True, populate_existing=True)
    call = db.get(AutoCall, call_id, with_for_update=True, populate_existing=True)
    if ab.status != "provisional" or call.status != "placed" or call.provider_ref != DISPATCHING:
        return
    setting = db.get(AutoSetting, ab.student_id, populate_existing=True)
    if not (setting and setting.opted_in and setting.call_consent):
        return _fallback(db, call, ab, "No consent for confirmation calls.", human=False)
    try:
        call.provider_ref = provider.place(request)
    except ProviderError:
        return _fallback(db, call, ab, "Bolna could not verify that the call was queued.", human=True)
    call.next_attempt_at, call.last_error = now + BOLNA_POLL_INTERVAL, None


def _poll_bolna(db: Session, call: AutoCall, ab: AutoBooking, now: datetime) -> None:
    setting = db.get(AutoSetting, ab.student_id, populate_existing=True)
    if not (setting and setting.opted_in and setting.call_consent):
        return _fallback(db, call, ab, "No consent for confirmation calls.", human=False)
    if call.provider_ref == DISPATCHING:
        return _fallback(db, call, ab, "Bolna call dispatch was interrupted.", human=True)
    try:
        provider = get_provider()
        if not isinstance(provider, BolnaProvider):
            raise ProviderDisabled("Bolna is no longer configured.")
        outcome = provider.outcome(call.provider_ref)
    except ProviderDisabled:
        return _fallback(db, call, ab, "Bolna is no longer configured.", human=True)
    except ProviderError:
        outcome = None
    if outcome is None:
        call.next_attempt_at = now + BOLNA_POLL_INTERVAL
    else:
        record_outcome(db, call, outcome, now)


def _place(db: Session, call: AutoCall, ab: AutoBooking, now: datetime) -> None:
    setting = db.get(AutoSetting, ab.student_id)
    if not (setting and setting.opted_in and setting.call_consent):
        return _fallback(db, call, ab, "No consent for confirmation calls.", human=False)
    if call.attempts >= MAX_ATTEMPTS:
        return _fallback(db, call, ab, "Confirmation call retries exhausted.", human=True)
    booking = db.get(Booking, ab.booking_id)
    try:
        provider = get_provider()
        phone, pickup, slots = "", None, ()
        start = _utc(booking.start_at).astimezone(ZoneInfo("Asia/Kolkata")).isoformat()
        if isinstance(provider, BolnaProvider):
            student = db.get(Student, ab.student_id)
            phone = provider.recipient_number(student.phone if student else None)
            request = CallRequest(f"firstgear-auto-call-{call.id}", ab.student_id, booking.id, start,
                                  phone=phone, pickup=booking.pickup, call_id=call.id)
            return _place_bolna(db, call, ab, now, provider, request)
        if isinstance(provider, HTTPSProvider):
            student = db.get(Student, ab.student_id)
            phone, pickup = (student.phone or "") if student else "", booking.pickup
            try:
                available = scheduling.list_availability(
                    db, category=booking.category, kind=booking.kind, student_id=ab.student_id,
                    range_start=now + max(CONFIRMATION_CUTOFF, timedelta(minutes=scheduling.settings_for(db)["minimum_notice_minutes"])),
                    range_end=now + timedelta(days=SEARCH_DAYS), route_id=booking.route_id,
                    instructor_id=booking.instructor_id,
                    pickup=booking.pickup, dropoff=booking.dropoff, omit_booking_id=booking.id)
                slots = tuple((_utc(s.start_at).astimezone(ZoneInfo("Asia/Kolkata")).isoformat(),
                               _utc(s.end_at).astimezone(ZoneInfo("Asia/Kolkata")).isoformat())
                              for s in available if not s.preference_mismatches)[:10]
            except HTTPException:
                slots = ()  # Never invent alternatives when availability cannot be retrieved.
        call.attempts += 1
        call.next_attempt_at = now + RETRY_BASE * call.attempts
        ref = provider.place(CallRequest(
            f"firstgear-auto-call-{call.id}", ab.student_id, booking.id, start,
            phone=phone, pickup=pickup, availability=slots, call_id=call.id))
        if ref.startswith("sandbox:"):
            return _fallback(db, call, ab, "AI calling is disabled (sandbox).", human=True)
        call.provider_ref = ref
        call.status, call.last_error = "placed", None
    except ProviderDisabled as exc:
        _fallback(db, call, ab, str(exc), human=True)
    except ProviderError:
        call.status, call.last_error = "pending", "Call provider request failed."



def tick(db: Session, now: datetime | None = None) -> dict:
    """One worker pass: expire holds, place due calls, then reserve for armed students."""
    now = _utc(now or datetime.now(UTC))
    done = {"expired": 0, "calls": 0, "booked": 0}
    for ab_id in db.scalars(select(AutoBooking.id).where(
            AutoBooking.status == "provisional", AutoBooking.expires_at <= now)).all():
        try:
            ab = db.get(AutoBooking, ab_id, with_for_update=True, populate_existing=True)
            if ab and ab.status == "provisional" and _utc(ab.expires_at) <= now:
                _expire(db, ab, now)
                done["expired"] += 1
            db.commit()
        except Exception:
            db.rollback()
            log.exception("auto-expire failed booking=%s", ab_id)
    for call_id in db.scalars(select(AutoCall.id).where(
            AutoCall.next_attempt_at <= now,
            or_(AutoCall.status == "pending", and_(
                AutoCall.status == "placed", AutoCall.provider_ref.startswith(REFERENCE_PREFIX))))).all():
        try:
            call = db.get(AutoCall, call_id)
            if call is None:
                continue
            ab = db.get(AutoBooking, call.auto_booking_id, with_for_update=True, populate_existing=True)
            call = db.get(AutoCall, call_id, with_for_update=True, populate_existing=True)
            if (ab and call and _utc(call.next_attempt_at) <= now and ab.status == "provisional"
                    and now < _utc(ab.expires_at)):
                if call.status == "pending":
                    _place(db, call, ab, now)
                    done["calls"] += 1
                elif call.status == "placed" and (call.provider_ref or "").startswith(REFERENCE_PREFIX):
                    _poll_bolna(db, call, ab, now)
            db.commit()
        except Exception:
            db.rollback()
            log.exception("auto-call failed call=%s", call_id)
    for student_id in db.scalars(select(AutoSetting.student_id).where(
            AutoSetting.state == "armed", AutoSetting.opted_in)).all():
        try:
            done["booked"] += _book_one(db, student_id, now) and 1 or 0
            db.commit()
        except (IntegrityError, HTTPException) as exc:
            db.rollback()
            log.warning("auto-book failed student=%s: %s", student_id, exc)
    return done
