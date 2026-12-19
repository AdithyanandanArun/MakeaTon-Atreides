"""Fleet scores, receipt reimbursements and driving turns on an isolated SQLite database."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import func, select

from app.api.router import api_router as _model_registry  # noqa: F401
from app.modules.fleet.models import VehicleUse
from app.modules.fleet.plus import Reimbursement
from app.modules.reports.models import Expense
from app.modules.scheduling.models import Booking
from test_fleet import FLEET, _car, fleet_client  # noqa: F401

PDF = b"%PDF-1.4 receipt one"
NOW = datetime.now(UTC)


def as_user(user, role, uid):
    user.role, user.id = role, uid


def booking(sessions, vehicle_id, start=None, status="completed", instructor=7):
    start = start or NOW - timedelta(hours=3)
    with sessions() as db:
        row = Booking(vehicle_id=vehicle_id, instructor_id=instructor, student_id=11, start_at=start,
                      end_at=start + timedelta(hours=1), kind="practical", status=status,
                      category="four_wheeler")
        db.add(row)
        db.commit()
        return row.id


def claim(client, booking_id, content=PDF, **over):
    data = {"booking_id": booking_id, "category": "fuel", "amount": "500.00", "litres": "5",
            "expense_date": NOW.date().isoformat(), "description": "Pump top-up", **over}
    return client.post(f"{FLEET}/reimbursements", data=data, files={"receipt": ("r.pdf", content, "application/pdf")})


def test_scores_use_equal_weights_targets_and_flag_insufficient_data(fleet_client):
    client, user, sessions = fleet_client
    car = _car(client)
    empty = client.get(f"{FLEET}/scores", params={"vehicle_id": car}).json()[0]
    assert empty["status"] == "insufficient_data" and empty["score"] is None
    assert len(empty["insufficient"]) == 4
    assert empty["distance_km"] is None
    assert empty["cost_per_session"] is None and empty["rating"] is None

    day = lambda n: (NOW - timedelta(days=n)).isoformat()  # noqa: E731
    for n, odo, litres in ((30, 1000, "10"), (20, 1200, "10"), (10, 1400, "10")):
        price = Decimal("100.00")
        assert client.post(f"{FLEET}/expenses", json={
            "vehicle_id": car, "category": "fuel", "amount": str(Decimal(litres) * price), "details": "fill",
            "litres": litres, "unit_price": "100.00", "odometer": odo, "incurred_at": day(n)}).status_code == 201
    # The service at day 40 came due at day 25; the next service on day 26 met it.
    for n, due in ((40, (NOW - timedelta(days=25)).date()), (26, None)):
        assert client.post(f"{FLEET}/expenses", json={
            "vehicle_id": car, "category": "maintenance", "amount": "200.00", "details": "service",
            "incurred_at": day(n), **({"next_due": due.isoformat()} if due else {})}).status_code == 201
    with sessions() as db:
        db.add(VehicleUse(vehicle_id=car, actor_id=1, driver="A", start_at=NOW - timedelta(days=35),
                          end_at=NOW - timedelta(days=34), start_km=1000, end_km=1400))
        db.commit()
    score = client.get(f"{FLEET}/scores", params={"vehicle_id": car}).json()[0]
    parts = score["components"]
    assert score["distance_km"] == 400
    assert parts["fuel_efficiency"]["value"] == 20.0  # 400 km on the last 20 litres
    assert parts["fuel_efficiency"]["score"] == 100.0  # target 14 km/l
    assert parts["service_adherence"]["value"] == 100.0
    assert parts["cost_per_km"]["value"] == round((3000 + 400) / 400, 2)
    assert parts["breakdown_frequency"]["score"] == 100.0
    # cost 8.5/km vs target 8 scores 94; the other three parts are 100, equally weighted.
    assert score["status"] == "scored" and score["score"] == 98.5

    assert score["rating"] == 4.9
    assert score["running_cost"] == 3400 and score["cost_per_session"] is None
    first = booking(sessions, car)
    shared = booking(sessions, car)
    with sessions() as db:
        db.get(Booking, shared).session_id = first
        db.get(Booking, shared).student_id = 12
        db.commit()
    booking(sessions, car, status="cancelled")
    booking(sessions, car, start=NOW - timedelta(days=100))
    def current():
        return client.get(f"{FLEET}/scores", params={"vehicle_id": car}).json()[0]
    assert current()["cost_per_session"] == 3400
    booking(sessions, car, start=NOW - timedelta(days=3))
    assert current()["session_count"] == 2 and current()["cost_per_session"] == 1700

    # Configurable targets: only managers; a tight cost target lowers just that part.
    body = {"category": "four_wheeler", "fuel_km_per_litre": "40", "service_adherence_pct": "100",
            "max_cost_per_km": "4.25", "max_breakdowns_per_1000km": "1"}
    as_user(user, "staff", 2)
    assert client.put(f"{FLEET}/score-targets", json=body).status_code == 403
    as_user(user, "manager", 1)
    assert client.put(f"{FLEET}/score-targets", json=body).status_code == 200
    again = client.get(f"{FLEET}/scores", params={"vehicle_id": car}).json()[0]["components"]
    assert again["fuel_efficiency"]["score"] == 50.0 and again["cost_per_km"]["score"] == 50.0
    assert client.put(f"{FLEET}/score-targets", json={**body, "fuel_km_per_litre": "0"}).status_code == 422


def test_score_lists_missing_distance_instead_of_guessing(fleet_client):
    client, _, sessions = fleet_client
    car = _car(client)
    with sessions() as db:
        db.add(VehicleUse(vehicle_id=car, actor_id=1, driver="A", start_at=NOW - timedelta(days=2),
                          end_at=NOW - timedelta(days=1)))
        db.commit()
    score = client.get(f"{FLEET}/scores", params={"vehicle_id": car}).json()[0]
    assert {"cost_per_km", "breakdown_frequency"} <= set(score["insufficient"])
    assert score["components"]["cost_per_km"]["score"] is None


def test_reimbursement_flow_links_one_expense_and_blocks_duplicates(fleet_client):
    client, user, sessions = fleet_client
    car = _car(client)
    session = booking(sessions, car)
    as_user(user, "instructor", 7)
    first = claim(client, session)
    assert first.status_code == 201, first.text
    claim_id = first.json()["id"]
    assert first.json()["vehicle_id"] == car and "receipt_content" not in first.json()
    # Same receipt bytes, or the same cost on the same session, is a duplicate.
    assert claim(client, session, amount="600.00").status_code == 409
    assert claim(client, session, content=PDF + b"x").status_code == 409
    assert claim(client, booking(sessions, car, NOW - timedelta(hours=9)), content=b"%PDF-other",
                 amount="40", litres=None, category="toll").status_code == 201
    assert claim(client, session, content=b"%PDF-9", amount="1", category="toll", litres="2").status_code == 422
    assert claim(client, session, content=b"not a pdf").status_code == 415
    other = booking(sessions, car, instructor=8)
    assert claim(client, other, content=b"%PDF-x").status_code == 403
    assert claim(client, session, content=b"%PDF-f", expense_date="2999-01-01").status_code == 422
    assert client.get(f"{FLEET}/reimbursements/{claim_id}/receipt").content == PDF

    # Instructors cannot decide; managers need a reason to reject or return a claim.
    assert client.post(f"{FLEET}/reimbursements/{claim_id}/approve").status_code == 403
    as_user(user, "manager", 1)
    assert client.post(f"{FLEET}/reimbursements/{claim_id}/reject", json={"reason": ""}).status_code == 422
    back = client.post(f"{FLEET}/reimbursements/{claim_id}/request-correction", json={"reason": "Receipt is blurry"})
    assert back.json()["status"] == "needs_correction" and back.json()["decision_reason"] == "Receipt is blurry"
    assert client.post(f"{FLEET}/reimbursements/{claim_id}/approve").status_code == 409

    as_user(user, "instructor", 7)
    fixed = client.post(f"{FLEET}/reimbursements/{claim_id}/resubmit",
                        data={"amount": "450.00", "litres": "4.5"},
                        files={"receipt": ("clear.pdf", b"%PDF-clear", "application/pdf")})
    assert fixed.status_code == 200 and fixed.json()["status"] == "pending"
    assert client.post(f"{FLEET}/reimbursements/{claim_id}/resubmit", data={"amount": "1"}).status_code == 409

    as_user(user, "manager", 1)
    approved = client.post(f"{FLEET}/reimbursements/{claim_id}/approve")
    assert approved.status_code == 200 and approved.json()["expense_id"]
    assert client.post(f"{FLEET}/reimbursements/{claim_id}/approve").status_code == 409
    assert client.post(f"{FLEET}/reimbursements/{claim_id}/reject", json={"reason": "late"}).status_code == 409
    with sessions() as db:
        expenses = db.scalars(select(Expense).where(Expense.category == "fuel")).all()
        assert [(e.amount, e.id) for e in expenses] == [(Decimal("450.00"), approved.json()["expense_id"])]
        assert db.scalar(select(func.count()).select_from(Expense)) == 1
    ops = client.get(f"{FLEET}/operations", params={"vehicle_id": car}).json()
    assert Decimal(str(ops["total"])) == Decimal("450.00")

    paid = client.post(f"{FLEET}/reimbursements/{claim_id}/reimburse", json={"payment_reference": "UTR1"})
    assert paid.json()["status"] == "reimbursed"
    assert client.post(f"{FLEET}/reimbursements/{claim_id}/reimburse", json={"payment_reference": "UTR2"}).status_code == 409


def test_rejected_claim_records_reason_and_can_be_filed_again(fleet_client):
    client, user, sessions = fleet_client
    session = booking(sessions, _car(client))
    as_user(user, "instructor", 7)
    claim_id = claim(client, session).json()["id"]
    as_user(user, "manager", 1)
    rejected = client.post(f"{FLEET}/reimbursements/{claim_id}/reject", json={"reason": "Not a school trip"})
    assert rejected.json()["decision_reason"] == "Not a school trip"
    as_user(user, "instructor", 7)
    assert claim(client, session).status_code == 201
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Expense)) == 0
        assert db.scalar(select(func.count()).select_from(Reimbursement)) == 2
    assert len(client.get(f"{FLEET}/reimbursements").json()) == 2


def test_manager_cannot_approve_own_claim(fleet_client):
    client, user, sessions = fleet_client
    session = booking(sessions, _car(client), instructor=1)
    claim_id = claim(client, session).json()["id"]
    assert client.post(f"{FLEET}/reimbursements/{claim_id}/approve").status_code == 403


def test_driving_turns_and_uncertain_fine_attribution(fleet_client):
    client, user, sessions = fleet_client
    car = _car(client)
    start = NOW - timedelta(minutes=50)
    session = booking(sessions, car, start, status="confirmed")
    as_user(user, "instructor", 7)
    t = lambda m: (start + timedelta(minutes=m)).isoformat()  # noqa: E731
    first = client.post(f"{FLEET}/turns", json={"booking_id": session, "role": "instructor", "started_at": t(1)})
    assert first.status_code == 201, first.text
    assert client.post(f"{FLEET}/turns", json={"booking_id": session, "role": "instructor"}).status_code == 409
    assert client.post(f"{FLEET}/turns", json={"booking_id": session, "role": "student",
                                               "started_at": t(0.5 / 60 * 0 + 0)}).status_code == 409
    handover = client.post(f"{FLEET}/turns", json={"booking_id": session, "role": "student", "started_at": t(20)})
    assert handover.status_code == 201
    turns = client.get(f"{FLEET}/turns", params={"booking_id": session}).json()
    assert turns[0]["ended_at"] == turns[1]["started_at"]
    assert client.post(f"{FLEET}/turns", json={"booking_id": session, "role": "student",
                                               "started_at": (NOW + timedelta(hours=1)).isoformat()}).status_code == 422
    as_user(user, "instructor", 8)
    assert client.get(f"{FLEET}/turns", params={"booking_id": session}).status_code == 403

    as_user(user, "manager", 1)

    def fine_at(minutes, ref):
        made = client.post(f"{FLEET}/fines", json={"vehicle_id": car, "violation_at": t(minutes), "details": "x",
                                                  "amount": "500", "reference": ref})
        assert made.status_code == 201, made.text
        return client.get(f"{FLEET}/fines/{made.json()['id']}/attribution").json()

    clear = fine_at(10, "A")
    assert clear["status"] == "attributed" and clear["candidates"][0]["role"] == "instructor"
    assert clear["candidates"][0]["instructor_id"] == 7
    edge = fine_at(20.5, "B")  # 30 s after the handover: clocks cannot separate drivers
    assert edge["status"] == "uncertain" and {c["role"] for c in edge["candidates"]} == {"instructor", "student"}
    assert fine_at(30, "C")["candidates"][0]["role"] == "student"
    assert fine_at(-30, "D")["status"] == "no_evidence"

    other = booking(sessions, car, NOW - timedelta(days=2))
    made = client.post(f"{FLEET}/fines", json={"vehicle_id": car, "violation_at": (NOW - timedelta(days=2, minutes=-10)).isoformat(),
                                              "details": "x", "amount": "500", "reference": "E"})
    booked = client.get(f"{FLEET}/fines/{made.json()['id']}/attribution").json()
    assert booked["status"] == "uncertain" and booked["candidates"][0]["booking_id"] == other

    open_turn = turns[1]["id"]
    assert client.post(f"{FLEET}/turns/{open_turn}/end", json={"ended_at": t(0)}).status_code == 422
    assert client.post(f"{FLEET}/turns/{open_turn}/end", json={"ended_at": t(40)}).json()["ended_at"]
    assert client.post(f"{FLEET}/turns/{open_turn}/end", json={}).status_code == 409
