from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.router import api_router  # noqa: F401
from app.db.base import Base
from app.modules.routes.api import (HomeRequestInput, ReviewInput, create_home_request,
    home_itinerary, list_home_requests, review_home_request)
from app.modules.routes.service import revoke_home_approvals_for_booking, validate_home_request
from app.modules.scheduling.models import Booking
from app.modules.scheduling.service import booking_views


def test_home_review_booking_maps_privacy_and_revoke():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        start = datetime.now(timezone.utc) + timedelta(days=30)
        booking = Booking(id=1, student_id=2, instructor_id=3, vehicle_id=4,
            category='two_wheeler', start_at=start, end_at=start + timedelta(hours=1),
            status='confirmed', kind='practical', journey_state='scheduled', pickup='School', dropoff='Park')
        db.add(booking); db.commit()
        student = SimpleNamespace(id=2, role='student')
        staff = SimpleNamespace(id=8, role='staff')
        request = create_home_request(HomeRequestInput(booking_id=1, kind='pickup', address='1 Private Road'), db, student)
        with pytest.raises(HTTPException):
            review_home_request(request['id'], ReviewInput(status='approved'), db, staff)
        review_home_request(request['id'], ReviewInput(status='approved', reviewed_context=request['review_context']), db, staff)
        assert booking.pickup == '1 Private Road'
        assert booking_views(db, [booking])[0]['pickup'] == '1 Private Road'
        directions = home_itinerary(request['id'], db, student)['directions_url']
        assert parse_qs(urlparse(directions).query)['origin'] == ['1 Private Road']
        assert validate_home_request(db, request['id'], booking_id=1, student_id=2, kind='pickup')
        assert list_home_requests(db, SimpleNamespace(id=5, role='instructor')) == []
        with pytest.raises(HTTPException):
            home_itinerary(request['id'], db, SimpleNamespace(id=5, role='student'))
        with pytest.raises(HTTPException):
            review_home_request(request['id'], ReviewInput(status='rejected'), db, staff)
        booking.instructor_id = 9
        with pytest.raises(HTTPException):
            validate_home_request(db, request['id'], booking_id=1, student_id=2, kind='pickup')
        assert revoke_home_approvals_for_booking(db, booking) == 1
        assert booking.pickup == 'School'  # restore the approved route stop, never the private address
        db.rollback()
        db.refresh(booking)
        assert booking.pickup == '1 Private Road'
        booking.status = 'completed'; db.commit()
        with pytest.raises(HTTPException):
            create_home_request(HomeRequestInput(booking_id=1, kind='pickup', address='Other'), db, student)
        assert revoke_home_approvals_for_booking(db, booking) == 0
        assert booking.pickup == '1 Private Road'
    engine.dispose()


def test_stale_review_and_history_protection():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        start = datetime.now(timezone.utc) + timedelta(days=3)
        booking = Booking(id=1, student_id=2, instructor_id=3, vehicle_id=4, category='two_wheeler',
            start_at=start, end_at=start + timedelta(hours=1), status='confirmed', kind='practical', journey_state='scheduled')
        db.add(booking); db.commit()
        req = create_home_request(HomeRequestInput(booking_id=1, kind='dropoff', address='Home'), db, SimpleNamespace(id=2, role='student'))
        booking.start_at += timedelta(hours=1); booking.end_at += timedelta(hours=1); db.commit()
        with pytest.raises(HTTPException) as error:
            review_home_request(req['id'], ReviewInput(status='approved', reviewed_context=req['review_context']), db, SimpleNamespace(id=8, role='staff'))
        assert error.value.status_code == 409
        booking.status = 'completed'; db.commit()
        with pytest.raises(HTTPException):
            review_home_request(req['id'], ReviewInput(status='rejected'), db, SimpleNamespace(id=8, role='staff'))
    engine.dispose()
