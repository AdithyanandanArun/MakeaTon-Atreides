"""Fleet weight configuration and incident downtime."""
from datetime import UTC, datetime, timedelta

from app.modules.fleet.models import Incident, VehicleUse
from test_fleet import FLEET, _car, fleet_client  # noqa: F401


def test_weights_validation_permissions_and_downtime(fleet_client):
    client, user, sessions = fleet_client
    car = _car(client)
    end = datetime.now(UTC) - timedelta(hours=1)
    start = end - timedelta(hours=10)
    with sessions() as db:
        db.add(Incident(vehicle_id=car, actor_id=1, details="Repair", severity="major",
                        created_at=start - timedelta(hours=2), resolved_at=start + timedelta(hours=3)))
        db.add(Incident(vehicle_id=car, actor_id=1, details="Overlapping repair", severity="minor",
                        created_at=start + timedelta(hours=2), resolved_at=start + timedelta(hours=5)))
        db.commit()
    params = {"vehicle_id": car, "start_at": start.isoformat(), "end_at": end.isoformat()}
    result = client.get(f"{FLEET}/scores", params=params).json()[0]
    assert result["downtime_hours"] == 5
    assert list(result["weights"].values()) == [25, 25, 25, 25, 0]
    targets = client.get(f"{FLEET}/score-targets").json()["four_wheeler"]
    body = {k: targets[k] for k in ("fuel_km_per_litre", "service_adherence_pct", "max_cost_per_km", "max_breakdowns_per_1000km")}
    body.update(category="four_wheeler", fuel_weight=0, service_weight=0, cost_weight=0, breakdown_weight=100)
    assert client.put(f"{FLEET}/score-targets", json={**body, "breakdown_weight": 99}).status_code == 422
    user.role = "staff"
    assert client.put(f"{FLEET}/score-targets", json=body).status_code == 403
    user.role = "manager"
    assert client.put(f"{FLEET}/score-targets", json=body).status_code == 200
    result = client.get(f"{FLEET}/scores", params=params).json()[0]
    assert result["weights"]["breakdown_frequency"] == 100
    assert result["insufficient"] == ["breakdown_frequency"]

    with sessions() as db:
        db.add(VehicleUse(vehicle_id=car, actor_id=1, driver="A", start_at=start + timedelta(hours=1),
                          end_at=start + timedelta(hours=2), start_km=0, end_km=100))
        db.commit()
    result = client.get(f"{FLEET}/scores", params=params).json()[0]
    assert result["status"] == "scored" and result["score"] == 10

    body.update(breakdown_weight=0, downtime_weight=100, max_downtime_hours=2)
    assert client.put(f"{FLEET}/score-targets", json=body).status_code == 200
    result = client.get(f"{FLEET}/scores", params=params).json()[0]
    assert result["components"]["downtime"]["value"] == 5
    assert result["score"] == 40 and result["weights"]["downtime"] == 100
