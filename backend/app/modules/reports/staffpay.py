"""Staff punch clock, manager approval, corrections and duplicate-safe payouts.

Instructors are excluded: their pay comes from approved teaching records.
shortcut: an entry is paid at the rate in force when it started (no split across
a rate change mid-shift); split per rate period if shifts must straddle changes.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import DatabaseSession, OperationsUser
from app.modules.identity.models import OperationsAccount as Account
from app.modules.reports.models import StaffPayout, StaffRate, StaffTimeEntry
from app.modules.reports.attendance import AttendanceBreak, AttendanceSchedule

CENT = Decimal("0.01")
MISSED_AFTER = timedelta(hours=16)
STAFF_ROLES = ("staff", "manager")
CLOCK_ROLES = (*STAFF_ROLES, "instructor")
router = APIRouter(prefix="/reports/payroll/staff", tags=["staff pay"])


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _is_manager(user) -> bool:
    return user.role in ("manager", "owner")


def _manager_only(user) -> None:
    if not _is_manager(user):
        raise HTTPException(403, "Only managers can do this.")


def flags_for(entries: list[StaffTimeEntry], now: datetime | None = None) -> dict[int, list[str]]:
    """Missed punch-out and overlap flags, computed from the staff member's own non-rejected entries."""
    now = now or _now()
    live = [e for e in entries if e.status != "rejected"]
    span = lambda e: (_utc(e.punch_in_at), _utc(e.punch_out_at) if e.punch_out_at else max(now, _utc(e.punch_in_at)))
    result: dict[int, list[str]] = {e.id: [] for e in entries}
    for e in live:
        start, end = span(e)
        if e.punch_out_at is None and now - start > MISSED_AFTER:
            result[e.id].append("missed_punch_out")
        for other in live:
            if other.id != e.id and other.staff_id == e.staff_id:
                o_start, o_end = span(other)
                if start < o_end and o_start < end:
                    result[e.id].append("overlap")
                    break
    return result


def entry_view(entry: StaffTimeEntry, flags: list[str]) -> dict:
    minutes = None
    if entry.punch_out_at:
        minutes = int((_utc(entry.punch_out_at) - _utc(entry.punch_in_at)).total_seconds() // 60)
    return {
        "id": entry.id, "staff_id": entry.staff_id, "punch_in_at": entry.punch_in_at,
        "punch_out_at": entry.punch_out_at, "minutes": minutes, "status": entry.status,
        "flags": flags, "correction_reason": entry.correction_reason,
        "original_in_at": entry.original_in_at, "original_out_at": entry.original_out_at,
        "decision_note": entry.decision_note, "decided_by_id": entry.decided_by_id,
        "payout_id": entry.payout_id, "paid_amount": str(entry.paid_amount) if entry.paid_amount is not None else None,
    }


def _views(db: Session, rows: list[StaffTimeEntry]) -> list[dict]:
    flags = {}
    for staff_id in {r.staff_id for r in rows}:
        flags.update(flags_for(list(db.scalars(select(StaffTimeEntry).where(StaffTimeEntry.staff_id == staff_id)))))
    result = []
    for row in rows:
        view = entry_view(row, flags.get(row.id, []))
        schedule = db.scalar(select(AttendanceSchedule).where(AttendanceSchedule.entry_id == row.id))
        breaks = list(db.scalars(select(AttendanceBreak).where(AttendanceBreak.entry_id == row.id).order_by(AttendanceBreak.start_at)))
        view["breaks"] = [{"id": b.id, "start_at": b.start_at, "end_at": b.end_at} for b in breaks]
        view["schedule"] = {"expected_in_at": schedule.expected_in_at, "expected_out_at": schedule.expected_out_at} if schedule else None
        if schedule:
            if _utc(row.punch_in_at) > _utc(schedule.expected_in_at):
                view["flags"].append("late")
            if row.punch_out_at and _utc(row.punch_out_at) < _utc(schedule.expected_out_at):
                view["flags"].append("early")
        if view["minutes"] is not None:
            view["minutes"] = int(((_utc(row.punch_out_at) - _utc(row.punch_in_at)).total_seconds() - sum((_utc(b.end_at) - _utc(b.start_at)).total_seconds() for b in breaks)) // 60)
        result.append(view)
    return result


def _staff_member(db: Session, staff_id: int) -> Account:
    member = db.get(Account, staff_id)
    if member is None or member.role not in STAFF_ROLES:
        raise HTTPException(404, "Non-instructor staff member not found.")
    return member


def rate_at(db: Session, staff_id: int, at: datetime) -> StaffRate | None:
    at = _utc(at)
    for rate in db.scalars(select(StaffRate).where(StaffRate.staff_id == staff_id)
                           .order_by(StaffRate.effective_from.desc(), StaffRate.id.desc())):
        if _utc(rate.effective_from) <= at and (rate.effective_to is None or _utc(rate.effective_to) > at):
            return rate
    return None


def entry_amount(rate: Decimal, entry: StaffTimeEntry, db: Session) -> tuple[int, Decimal]:
    seconds = (_utc(entry.punch_out_at) - _utc(entry.punch_in_at)).total_seconds()
    seconds -= sum((_utc(b.end_at) - _utc(b.start_at)).total_seconds() for b in db.scalars(select(AttendanceBreak).where(AttendanceBreak.entry_id == entry.id)))
    minutes = int(seconds // 60)
    return minutes, (Decimal(minutes) * rate / Decimal(60)).quantize(CENT, rounding=ROUND_HALF_UP)


def _lock(db: Session, entry_id: int) -> StaffTimeEntry:
    entry = db.scalar(select(StaffTimeEntry).where(StaffTimeEntry.id == entry_id).with_for_update())
    if entry is None:
        raise HTTPException(404, "Time entry not found.")
    return entry


class RateIn(BaseModel):
    staff_id: int = Field(gt=0)
    hourly_rate: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    effective_from: AwareDatetime


class CorrectionIn(BaseModel):
    punch_in_at: AwareDatetime
    punch_out_at: AwareDatetime
    reason: str = Field(min_length=3, max_length=500)


class DecisionIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class PayoutIn(BaseModel):
    staff_id: int = Field(gt=0)
    start_at: AwareDatetime
    end_at: AwareDatetime
    method: str = Field(pattern="^(cash|card|upi|bank_transfer)$")
    reference: str | None = Field(default=None, max_length=160)
    idempotency_key: str = Field(min_length=8, max_length=128)


@router.post("/punch-in", status_code=status.HTTP_201_CREATED)
def punch_in(db: DatabaseSession, user: OperationsUser):
    if user.role not in CLOCK_ROLES:
        raise HTTPException(403, "The punch clock is available to staff and instructors.")
    if db.scalar(select(StaffTimeEntry.id).where(StaffTimeEntry.staff_id == user.id, StaffTimeEntry.punch_out_at.is_(None))):
        raise HTTPException(409, "You are already punched in.")
    entry = StaffTimeEntry(staff_id=user.id, punch_in_at=_now(), status="open")
    db.add(entry)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "You are already punched in.")
    return _views(db, [entry])[0]


@router.post("/punch-out")
def punch_out(db: DatabaseSession, user: OperationsUser):
    if user.role not in CLOCK_ROLES:
        raise HTTPException(403, "The punch clock is available to staff and instructors.")
    entry = db.scalar(select(StaffTimeEntry).where(
        StaffTimeEntry.staff_id == user.id, StaffTimeEntry.punch_out_at.is_(None)).with_for_update())
    if entry is None:
        raise HTTPException(409, "You are not punched in.")
    now = _now()
    if now - _utc(entry.punch_in_at) > MISSED_AFTER:
        raise HTTPException(409, "Punch-in is too old to close; submit a correction for manager approval.")
    entry.punch_out_at, entry.status = now, "pending"
    db.commit()
    return _views(db, [entry])[0]


@router.get("/entries")
def entries(db: DatabaseSession, user: OperationsUser, staff_id: int | None = Query(default=None, gt=0),
            entry_status: str | None = Query(default=None, alias="status"),
            start_at: AwareDatetime | None = None, end_at: AwareDatetime | None = None,
            limit: int = Query(default=200, ge=1, le=500)):
    if user.role not in CLOCK_ROLES:
        raise HTTPException(403, "Insufficient permissions.")
    if not _is_manager(user):
        staff_id = user.id
    query = select(StaffTimeEntry).order_by(StaffTimeEntry.punch_in_at.desc(), StaffTimeEntry.id.desc()).limit(limit)
    if staff_id is not None:
        query = query.where(StaffTimeEntry.staff_id == staff_id)
    if entry_status:
        query = query.where(StaffTimeEntry.status == entry_status)
    if start_at is not None:
        query = query.where(StaffTimeEntry.punch_in_at >= start_at)
    if end_at is not None:
        query = query.where(StaffTimeEntry.punch_in_at < end_at)
    return _views(db, list(db.scalars(query)))


@router.post("/entries/{entry_id}/correction")
def correct(entry_id: int, payload: CorrectionIn, db: DatabaseSession, user: OperationsUser):
    if user.role not in CLOCK_ROLES:
        raise HTTPException(403, "Insufficient permissions.")
    entry = _lock(db, entry_id)
    if entry.staff_id != user.id and not _is_manager(user):
        raise HTTPException(403, "You can only correct your own time.")
    if entry.payout_id is not None:
        raise HTTPException(409, "Paid time cannot be corrected.")
    if payload.punch_out_at <= payload.punch_in_at or payload.punch_out_at > _now():
        raise HTTPException(422, "Corrected times must be ordered and not in the future.")
    breaks = list(db.scalars(select(AttendanceBreak).where(AttendanceBreak.entry_id == entry.id)))
    if any(_utc(b.start_at) < payload.punch_in_at or _utc(b.end_at) > payload.punch_out_at for b in breaks):
        raise HTTPException(409, "Corrected times must contain all recorded breaks.")
    if not payload.reason.strip():
        raise HTTPException(422, "A correction needs a reason.")
    if entry.original_in_at is None:
        entry.original_in_at, entry.original_out_at = entry.punch_in_at, entry.punch_out_at
    entry.punch_in_at, entry.punch_out_at = payload.punch_in_at, payload.punch_out_at
    entry.correction_reason, entry.corrected_by_id = payload.reason.strip(), user.id
    # Any edit, even by a manager, voids prior approval and needs a fresh decision.
    entry.status, entry.decided_by_id, entry.decided_at = "pending", None, None
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Correction conflicts with your open punch.")
    return _views(db, [entry])[0]



class AttendanceRange(BaseModel):
    start_at: AwareDatetime
    end_at: AwareDatetime


def _editable(db, entry_id, user):
    entry = _lock(db, entry_id)
    if user.role not in CLOCK_ROLES or (entry.staff_id != user.id and not _is_manager(user)):
        raise HTTPException(403, "Insufficient permissions.")
    if entry.payout_id is not None:
        raise HTTPException(409, "Paid time is final.")
    return entry


@router.put("/entries/{entry_id}/schedule")
def set_schedule(entry_id: int, payload: AttendanceRange, db: DatabaseSession, user: OperationsUser):
    _manager_only(user)
    entry = _editable(db, entry_id, user)
    if payload.start_at >= payload.end_at:
        raise HTTPException(422, "Expected times must be ordered.")
    schedule = db.scalar(select(AttendanceSchedule).where(AttendanceSchedule.entry_id == entry.id))
    if schedule is None:
        schedule = AttendanceSchedule(entry_id=entry.id, expected_in_at=payload.start_at, expected_out_at=payload.end_at)
        db.add(schedule)
    else:
        schedule.expected_in_at, schedule.expected_out_at = payload.start_at, payload.end_at
    db.commit()
    return _views(db, [entry])[0]


@router.post("/entries/{entry_id}/breaks", status_code=201)
def add_break(entry_id: int, payload: AttendanceRange, db: DatabaseSession, user: OperationsUser):
    entry = _editable(db, entry_id, user)
    start, end = payload.start_at, payload.end_at
    if start >= end or start < _utc(entry.punch_in_at) or end > _now() or (entry.punch_out_at and end > _utc(entry.punch_out_at)):
        raise HTTPException(422, "Break must be ordered and within the recorded shift.")
    breaks = db.scalars(select(AttendanceBreak).where(AttendanceBreak.entry_id == entry.id))
    if any(start < _utc(b.end_at) and _utc(b.start_at) < end for b in breaks):
        raise HTTPException(409, "Break overlaps an existing break.")
    db.add(AttendanceBreak(entry_id=entry.id, start_at=start, end_at=end))
    if entry.status == "approved":
        entry.status, entry.decided_by_id, entry.decided_at = "pending", None, None
    db.commit()
    return _views(db, [entry])[0]


@router.delete("/entries/{entry_id}/breaks/{break_id}")
def delete_break(entry_id: int, break_id: int, db: DatabaseSession, user: OperationsUser):
    entry = _editable(db, entry_id, user)
    item = db.get(AttendanceBreak, break_id)
    if item is None or item.entry_id != entry.id:
        raise HTTPException(404, "Break not found.")
    db.delete(item)
    if entry.status == "approved":
        entry.status, entry.decided_by_id, entry.decided_at = "pending", None, None
    db.commit()
    return _views(db, [entry])[0]

def _decide(db, entry_id, user, new_status, note):
    _manager_only(user)
    entry = _lock(db, entry_id)
    if entry.payout_id is not None:
        raise HTTPException(409, "Paid time is final.")
    if entry.status != "pending":
        raise HTTPException(409, f"Only pending entries can be decided; this one is {entry.status}.")
    if new_status == "approved":
        if entry.staff_id == user.id:
            raise HTTPException(403, "Managers cannot approve their own time.")
        blocking = flags_for(list(db.scalars(select(StaffTimeEntry).where(StaffTimeEntry.staff_id == entry.staff_id))))[entry.id]
        if blocking:
            raise HTTPException(409, f"Resolve flags before approving: {', '.join(blocking)}.")
    entry.status, entry.decided_by_id, entry.decided_at, entry.decision_note = new_status, user.id, _now(), note
    db.commit()
    return _views(db, [entry])[0]


@router.post("/entries/{entry_id}/approve")
def approve(entry_id: int, db: DatabaseSession, user: OperationsUser, payload: DecisionIn | None = None):
    return _decide(db, entry_id, user, "approved", payload.note if payload else None)


@router.post("/entries/{entry_id}/reject")
def reject(entry_id: int, payload: DecisionIn, db: DatabaseSession, user: OperationsUser):
    if not payload.note:
        raise HTTPException(422, "A rejection needs a note.")
    return _decide(db, entry_id, user, "rejected", payload.note)


@router.get("/rates")
def rates(db: DatabaseSession, user: OperationsUser, staff_id: int | None = Query(default=None, gt=0)):
    _manager_only(user)
    query = select(StaffRate).order_by(StaffRate.staff_id, StaffRate.effective_from.desc())
    if staff_id:
        query = query.where(StaffRate.staff_id == staff_id)
    return [{"id": r.id, "staff_id": r.staff_id, "hourly_rate": str(r.hourly_rate),
             "effective_from": r.effective_from, "effective_to": r.effective_to} for r in db.scalars(query.limit(500))]


@router.post("/rates", status_code=status.HTTP_201_CREATED)
def add_rate(payload: RateIn, db: DatabaseSession, user: OperationsUser):
    """Insert a rate period; the previous period is closed at the new start, later ones are kept."""
    _manager_only(user)
    _staff_member(db, payload.staff_id)
    start = _utc(payload.effective_from)
    existing = list(db.scalars(select(StaffRate).where(StaffRate.staff_id == payload.staff_id).order_by(StaffRate.effective_from)))
    if any(_utc(r.effective_from) == start for r in existing):
        raise HTTPException(409, "A rate already starts at this time.")
    earlier = [r for r in existing if _utc(r.effective_from) < start]
    later = next((r for r in existing if _utc(r.effective_from) > start), None)
    if earlier:
        earlier[-1].effective_to = start
    rate = StaffRate(staff_id=payload.staff_id, hourly_rate=payload.hourly_rate, effective_from=start,
                     effective_to=later.effective_from if later else None, created_by_id=user.id)
    db.add(rate)
    db.commit()
    return {"id": rate.id, "staff_id": rate.staff_id, "hourly_rate": str(rate.hourly_rate),
            "effective_from": rate.effective_from, "effective_to": rate.effective_to}


def _payout_view(p: StaffPayout) -> dict:
    return {"id": p.id, "staff_id": p.staff_id, "start_at": p.start_at, "end_at": p.end_at, "minutes": p.minutes,
            "amount": str(p.amount), "method": p.method, "reference": p.reference,
            "idempotency_key": p.idempotency_key, "paid_at": p.paid_at}


@router.get("/payouts")
def payouts(db: DatabaseSession, user: OperationsUser, limit: int = Query(default=100, ge=1, le=500)):
    _manager_only(user)
    return [_payout_view(p) for p in db.scalars(select(StaffPayout).order_by(StaffPayout.id.desc()).limit(limit))]


@router.post("/payouts", status_code=status.HTTP_201_CREATED)
def pay_out(payload: PayoutIn, db: DatabaseSession, user: OperationsUser):
    _manager_only(user)
    if payload.start_at >= payload.end_at:
        raise HTTPException(422, "start_at must be earlier than end_at.")
    start, end = _utc(payload.start_at), _utc(payload.end_at)
    same = lambda p: (p.staff_id, _utc(p.start_at), _utc(p.end_at), p.method, p.reference) == (
        payload.staff_id, start, end, payload.method, payload.reference)
    prior = db.scalar(select(StaffPayout).where(StaffPayout.idempotency_key == payload.idempotency_key))
    if prior is not None:
        if not same(prior):
            raise HTTPException(409, "Idempotency key was already used for another payout.")
        return _payout_view(prior)
    _staff_member(db, payload.staff_id)
    rows = list(db.scalars(select(StaffTimeEntry).where(
        StaffTimeEntry.staff_id == payload.staff_id, StaffTimeEntry.status == "approved",
        StaffTimeEntry.payout_id.is_(None), StaffTimeEntry.punch_in_at >= start, StaffTimeEntry.punch_in_at < end,
    ).order_by(StaffTimeEntry.punch_in_at).with_for_update()))
    if not rows:
        raise HTTPException(409, "No approved, unpaid time in this period.")
    all_entries = list(db.scalars(select(StaffTimeEntry).where(StaffTimeEntry.staff_id == payload.staff_id)))
    flags = flags_for(all_entries)
    if any(flags[row.id] for row in rows):
        raise HTTPException(409, "Resolve attendance overlaps before paying.")
    priced = []
    for row in rows:
        rate = rate_at(db, row.staff_id, row.punch_in_at)
        if rate is None:
            raise HTTPException(409, f"No pay rate in force at {_utc(row.punch_in_at).isoformat()}.")
        priced.append((row, rate.hourly_rate, *entry_amount(rate.hourly_rate, row, db)))
    total = sum((p[3] for p in priced), Decimal("0.00"))
    if total <= 0:
        raise HTTPException(409, "Approved time does not produce a payable amount.")
    payout = StaffPayout(staff_id=payload.staff_id, start_at=start, end_at=end, minutes=sum(p[2] for p in priced),
                         amount=total, method=payload.method, reference=payload.reference,
                         idempotency_key=payload.idempotency_key, paid_by_id=user.id)
    db.add(payout)
    try:
        db.flush()
        for row, hourly, _, amount in priced:
            row.payout_id, row.paid_rate, row.paid_amount = payout.id, hourly, amount
        db.commit()
    except IntegrityError:
        db.rollback()
        retry = db.scalar(select(StaffPayout).where(StaffPayout.idempotency_key == payload.idempotency_key))
        if retry is not None and same(retry):
            return _payout_view(retry)
        raise HTTPException(409, "Payout conflicts with another request.")
    return _payout_view(payout)


def staff_accrual(db: Session, start_at: datetime, end_at: datetime) -> dict:
    """Approved staff time by start date: frozen amounts once paid, current rates before."""
    due = paid_total = Decimal("0.00")
    missing = 0
    for row in db.scalars(select(StaffTimeEntry).where(
            StaffTimeEntry.status == "approved", StaffTimeEntry.punch_in_at >= start_at, StaffTimeEntry.punch_in_at < end_at)):
        if row.paid_amount is not None:
            due += row.paid_amount
            continue
        rate = rate_at(db, row.staff_id, row.punch_in_at)
        if rate is None:
            missing += 1
        else:
            due += entry_amount(rate.hourly_rate, row, db)[1]
    paid_total = sum((p.amount for p in db.scalars(select(StaffPayout).where(
        StaffPayout.paid_at >= start_at, StaffPayout.paid_at < end_at))), Decimal("0.00"))
    return {"due": due.quantize(CENT), "paid": paid_total.quantize(CENT), "missing_rate_count": missing}
