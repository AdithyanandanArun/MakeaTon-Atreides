from datetime import datetime, timedelta
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from app.api.router import api_router  # noqa: F401
from app.db.base import Base
from app.modules.routes.api import HomeRequestInput, Itinerary, ReviewInput, create_home_request, list_home_requests, review_home_request, save, suggestions
from app.modules.routes.service import validate_home_request
from app.modules.scheduling.models import Booking


def test_routeplus():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        start = datetime(2027, 1, 1)
        db.add(Booking(id=10, student_id=2, instructor_id=3, vehicle_id=1, category='two_wheeler', start_at=start, end_at=start + timedelta(hours=1), status='confirmed', kind='practical', journey_state='scheduled'))
        db.commit()
        manager = SimpleNamespace(id=1, role='manager')
        route = save(Itinerary(name='Town', categories=['two_wheeler'], pickups=['School'], dropoffs=['Park'], distance_km=5, duration_minutes=30, difficulty='beginner', stops=[dict(name='Park', latitude=10, longitude=76), dict(name='School', latitude=10.01, longitude=76)]), db, manager)
        assert [s['name'] for s in route.stops] == ['Park', 'School']
        assert [s['stop']['name'] for s in suggestions(db, manager, latitude=10.01, longitude=76)] == ['School', 'Park']
        assert len(suggestions(db, manager, address='park')) == 1
        with pytest.raises(HTTPException): suggestions(db, manager, latitude=10)
        student = SimpleNamespace(id=2, role='student')
        item = create_home_request(HomeRequestInput(booking_id=10, kind='pickup', address='Private home'), db, student)
        assert item['status'] == 'pending' and item['start_at']
        with pytest.raises(HTTPException): validate_home_request(db, item['id'], booking_id=10, student_id=2, kind='pickup')
        assert list_home_requests(db, SimpleNamespace(id=4, role='student')) == []
        assert list_home_requests(db, SimpleNamespace(id=4, role='instructor')) == []
        instructor = SimpleNamespace(id=3, role='instructor')
        assert list_home_requests(db, instructor)[0]['address'] == 'Private home'
        with pytest.raises(HTTPException): review_home_request(item['id'], ReviewInput(status='approved'), db, instructor)
        review_home_request(item['id'], ReviewInput(status='approved', reviewed_context=item['review_context']), db, manager)
        with pytest.raises(HTTPException): review_home_request(item['id'], ReviewInput(status='rejected'), db, manager)
        assert validate_home_request(db, item['id'], booking_id=10, student_id=2, kind='pickup').address == 'Private home'
        with pytest.raises(HTTPException): validate_home_request(db, item['id'], booking_id=10, student_id=2, kind='dropoff')
    engine.dispose()
