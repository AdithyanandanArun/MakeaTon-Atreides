from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.modules.scheduling import service


@pytest.mark.parametrize("lead,consumed", [(timedelta(hours=3), False), (timedelta(hours=3, microseconds=-1), True), (timedelta(hours=4), False)])
def test_student_cancellation_three_hour_boundary(monkeypatch, lead, consumed):
    now = datetime(2030, 1, 1, tzinfo=UTC)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr(service, "datetime", Clock)
    monkeypatch.setattr(service, "_assert_booking_access", lambda *_: None)
    monkeypatch.setattr(service, "notify_student", lambda *_: None)
    monkeypatch.setattr(service, "_event", lambda *_: None)
    monkeypatch.setattr(service, "_offer_waitlist", lambda *_: None)
    monkeypatch.setattr(service, "_other_active_seats", lambda *_: 0)
    settlements = []
    monkeypatch.setattr(service, "_credit_service", lambda: (None, lambda *a, **kw: settlements.append(kw.get("consume_cancellation", False))))
    booking = SimpleNamespace(id=1, session_id=1, status="confirmed", journey_state="scheduled", start_at=now + lead, kind="practical", student_id=1)
    service.cancel_booking(SimpleNamespace(flush=lambda: None, scalar=lambda *_: None, get=lambda *_: None), booking, SimpleNamespace(role="student"))
    assert settlements == [consumed]
