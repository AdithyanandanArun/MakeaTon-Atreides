"""SPEC §27 case 23. Inspect generated URLs locally without contacting Maps."""

from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from app.api.dependencies import DatabaseSession, get_db, operations_user
from app.main import app
from app.modules.identity.models import OperationsAccount
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from test_audit_booking import school  # noqa: F401
from test_scheduling import isolated_postgres  # noqa: F401


def assert_directions(record, pickup, dropoff, checkpoints):
    assert (record["pickup"], record["dropoff"]) == (pickup, dropoff)
    url = urlsplit(record["directions_url"])
    assert (url.scheme, url.netloc, url.path, url.fragment) == (
        "https",
        "www.google.com",
        "/maps/dir/",
        "",
    )
    assert url.query.isascii() and " " not in url.query and "|" not in url.query
    assert parse_qs(url.query, strict_parsing=True, keep_blank_values=True) == {
        "api": ["1"],
        "origin": [pickup],
        "destination": [dropoff],
        "waypoints": ["|".join(checkpoints)],
    }


def test_saved_stops_and_current_waypoints_follow_booking(
    school,  # noqa: F811
    isolated_postgres,  # noqa: F811
    monkeypatch,
):
    pickup = "Café + Station #2"
    dropoff = "Park & Ride, Gate A/B"
    checkpoints = ["Zoo?exit=3&lane=2", "അമ്പലം + 50%", "Bridge #1"]
    route = school.route
    route.pickups = ["School", pickup]
    route.dropoffs = ["Campus", dropoff]
    route.checkpoints = checkpoints
    route_path = f"/api/v1/routes/{route.id}"
    actor_id = school.ids[0]
    manager_id = school.manager.id
    school.db.commit()

    def database():
        with Session(isolated_postgres) as db:
            yield db

    def actor(db: DatabaseSession):
        return db.get(OperationsAccount, actor_id)

    monkeypatch.setitem(app.dependency_overrides, get_db, database)
    monkeypatch.setitem(app.dependency_overrides, operations_user, actor)
    with TestClient(app) as client:

        def call(method, path, **kwargs):
            response = client.request(method, path, **kwargs)
            assert response.is_success, response.text
            return response.json()

        stops = {"pickup": pickup, "dropoff": dropoff}
        preview = call("GET", route_path + "/directions", params=stops)
        assert preview["waypoints"] == checkpoints
        assert_directions(preview, pickup, dropoff, checkpoints)
        bookings = "/api/v1/scheduling/bookings"
        payload = school.request.model_dump(mode="json") | stops
        saved = call("POST", bookings, json=payload)
        assert_directions(saved, pickup, dropoff, checkpoints)
        detail = f"{bookings}/{saved['id']}"
        assert_directions(call("GET", detail), pickup, dropoff, checkpoints)

        moved = call(
            "PATCH",
            detail + "/reschedule",
            json={
                "start_at": school.request.end_at.isoformat(),
                "end_at": (school.request.end_at + timedelta(hours=1)).isoformat(),
            },
        )
        assert_directions(moved, pickup, dropoff, checkpoints)

        actor_id = manager_id
        (itinerary,) = call("GET", "/api/v1/routes")
        reordered = checkpoints[::-1]
        call("PUT", route_path, json=itinerary | {"checkpoints": reordered})
        actor_id = school.coaches[0]
        updated = call("GET", detail)
        assert updated["route_id"] == route.id
        assert_directions(updated, pickup, dropoff, reordered)
        (timetable,) = call("GET", bookings)
        assert timetable["id"] == saved["id"]
        assert_directions(timetable, pickup, dropoff, reordered)

        actor_id = school.ids[1]
        alternative = call(
            "POST",
            bookings,
            json=payload
            | {
                "student_id": actor_id,
                "pickup": "School",
                "dropoff": "Campus",
            },
        )
        assert_directions(alternative, "School", "Campus", reordered)
        assert_directions(
            call("GET", f"{bookings}/{alternative['id']}"),
            "School",
            "Campus",
            reordered,
        )
