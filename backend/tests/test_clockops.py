from datetime import datetime, timedelta, timezone
from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dependencies import operations_user
from app.db.base import Base
from app.db.session import get_db
from app.modules.identity.models import OperationsAccount
from app.modules.reports.attendance import AttendanceBreak, AttendanceSchedule
from app.modules.reports.models import StaffPayout, StaffRate, StaffTimeEntry
from app.modules.reports.staffpay import router


def test_attendance_review_and_break_pay():
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    Base.metadata.create_all(engine, tables=[x.__table__ for x in (OperationsAccount, StaffPayout, StaffRate, StaffTimeEntry, AttendanceSchedule, AttendanceBreak)])
    db = sessionmaker(engine, expire_on_commit=False)()
    db.add_all([OperationsAccount(id=1, name='Manager', email='m@example.com', role='manager', active=True), OperationsAccount(id=2, name='Staff', email='s@example.com', role='staff', active=True)])
    start = datetime.now(timezone.utc) - timedelta(hours=4)
    entry = StaffTimeEntry(staff_id=2, punch_in_at=start, punch_out_at=start + timedelta(hours=3), status='pending')
    db.add_all([entry, StaffRate(staff_id=2, hourly_rate=Decimal('120'), effective_from=start - timedelta(days=1), created_by_id=1)])
    db.commit()
    app = FastAPI(); app.include_router(router)
    who = {'id': 1}
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[operations_user] = lambda: db.get(OperationsAccount, who['id'])
    c = TestClient(app); path = f'/reports/payroll/staff/entries/{entry.id}'
    def body(a, b): return {'start_at': a.isoformat(), 'end_at': b.isoformat()}
    result = c.put(path + '/schedule', json=body(start - timedelta(minutes=5), start + timedelta(hours=4)))
    assert set(result.json()['flags']) == {'late', 'early'}
    who['id'] = 2
    br = body(start + timedelta(hours=1), start + timedelta(hours=1, minutes=30))
    assert c.post(path + '/breaks', json=br).json()['minutes'] == 150
    assert c.post(path + '/breaks', json=br).status_code == 409
    assert c.post(path + '/correction', json={'punch_in_at': start.isoformat(), 'punch_out_at': (start + timedelta(minutes=30)).isoformat(), 'reason': 'fix'}).status_code == 409
    who['id'] = 1
    assert c.post(path + '/approve').status_code == 200
    payout = c.post('/reports/payroll/staff/payouts', json={'staff_id': 2, 'start_at': (start - timedelta(days=1)).isoformat(), 'end_at': (start + timedelta(days=1)).isoformat(), 'method': 'cash', 'idempotency_key': 'clockops-test'})
    assert payout.status_code == 201 and payout.json()['amount'] == '300.00'
    assert c.delete(path + '/breaks/1').status_code == 409
    db.close(); engine.dispose()
