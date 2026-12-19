from fastapi import HTTPException
from .models import Route


def validate_route(db, route_id, category, pickup, dropoff, *, minutes):
    route = db.get(Route, route_id)
    if not (
        route
        and route.active
        and category in route.categories
        and pickup in route.pickups
        and dropoff in route.dropoffs
    ):
        raise HTTPException(
            422, "Choose an active route and valid stops for this category."
        )
    if route.duration_minutes > minutes:
        raise HTTPException(422, "Choose a route that fits the session duration.")
    return route


def nearby_stops(routes, *, latitude=None, longitude=None, address=None, category=None):
    """Rank pinned stops by straight-line distance or match their names locally."""
    from math import asin, cos, radians, sin, sqrt

    results = []
    term = (address or "").strip().casefold()
    for route in routes:
        if not route.active or (category and category not in route.categories):
            continue
        for index, stop in enumerate(route.stops or []):
            if latitude is not None:
                lat1, lat2 = radians(latitude), radians(stop["latitude"])
                dlat = lat2 - lat1
                dlon = radians(stop["longitude"] - longitude)
                a = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
                distance = 12742 * asin(min(1, sqrt(a)))
            else:
                distance = None
                if term and term not in stop["name"].casefold():
                    continue
            results.append({"route_id": route.id, "route_name": route.name, "position": index,
                            "stop": stop, "distance_km": round(distance, 2) if distance is not None else None})
    return sorted(results, key=lambda row: (row["distance_km"] if row["distance_km"] is not None else 0, row["route_name"], row["position"]))


def validate_home_request(db, request_id, *, booking_id, student_id, kind):
    """Call from booking validation before accepting a home stop."""
    from .models import HomeStopRequest
    item = db.get(HomeStopRequest, request_id)
    from app.modules.scheduling.models import Booking
    booking = db.get(Booking, booking_id)
    if not item or not booking or item.status != "approved" or item.booking_id != booking_id or item.student_id != student_id or item.kind != kind or not home_approval_current(item, booking):
        raise HTTPException(422, "An approved home stop for this lesson is required.")
    return item


def booking_context(booking):
    """Fields whose change requires a new review, encoded consistently across databases."""
    from datetime import timezone
    def timestamp(value):
        return value.replace(tzinfo=timezone.utc).isoformat() if value.tzinfo is None else value.astimezone(timezone.utc).isoformat()
    return {"student_id": booking.student_id, "instructor_id": booking.instructor_id,
            "vehicle_id": booking.vehicle_id, "route_id": booking.route_id,
            "category": booking.category, "kind": booking.kind,
            "start_at": timestamp(booking.start_at), "end_at": timestamp(booking.end_at)}


def home_approval_current(item, booking):
    return (item.reviewed_context is not None and all((item.reviewed_context or {}).get(k) == v for k, v in booking_context(booking).items())
            and booking.student_id == item.student_id and booking.status in ("confirmed", "attended")
            and getattr(booking, item.kind, None) == item.address)


def revoke_home_approvals_for_booking(db, booking):
    """Before a schedule/assignment change, call in the booking transaction with its row locked.

    Clears only stops installed by an approval, preserves request history, and never commits.
    Invoke before changing the booking; a new request and review is required afterwards.
    """
    from datetime import datetime, timezone
    from sqlalchemy import select
    from .models import HomeStopRequest
    items = db.scalars(select(HomeStopRequest).where(
        HomeStopRequest.booking_id == booking.id, HomeStopRequest.status == "approved"
    ).with_for_update()).all()
    start = booking.start_at
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if booking.status != "confirmed" or start <= datetime.now(timezone.utc):
        return 0
    for item in items:
        if getattr(booking, item.kind, None) == item.address:
            setattr(booking, item.kind, (item.reviewed_context or {}).get("original_stop"))
        item.status = "revoked"
    db.flush()
    return len(items)
