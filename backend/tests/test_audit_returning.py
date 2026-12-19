"""Section 27 cases 4 and 18 on a migrated disposable PostgreSQL database."""

from datetime import datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_family_admissions import API, activate_walk_in, admit, checked, clients  # noqa: F401
from test_student_workflow import proof, pytestmark  # noqa: F401

from app.modules.identity.models import Role
from app.modules.instructors.service import SCHOOL
from app.modules.scheduling import service as scheduling

CATEGORY = "four_wheeler"
COURSES = f"{API}/courses"
BOOKINGS = f"{API}/scheduling/bookings"
BILLING = f"{API}/billing"


def course(manager, name, price, **terms):
    return checked(manager.post(COURSES, json={
        "name": name, "category": CATEGORY, "price": price, "duration_days": 30,
        "lesson_count": 1, "prerequisites": ["approved_registration", "valid_learner_licence"],
        **terms,
    }))


def purchase(s, offer):
    terms = {"student_id": s.id, "course_id": offer["id"]}
    enrolment = checked(s.student.post(f"{COURSES}/enrolments", json=terms), 201)
    invoice = checked(s.manager.post(f"{BILLING}/invoices", json={
        **terms, "enrolment_id": enrolment["id"], "category": CATEGORY,
    }), 201)
    assert invoice["total_lessons"] == offer["lesson_count"]
    return enrolment, invoice


def pay(s, invoice, amount):
    assert Decimal(invoice["total_amount"]) == amount
    checked(s.manager.post(f"{BILLING}/invoices/{invoice['id']}/payments", json={
        "amount": amount, "method": "cash", "idempotency_key": uuid4().hex,
    }), 201)


def balance(s):
    row, = checked(s.student.get(f"{BILLING}/overview"))["balances"]
    assert (row["student_id"], row["category"]) == (s.id, CATEGORY)
    return row["available"], row["reserved"], row["used"]


@pytest.fixture
def learner(clients):  # noqa: F811
    manager = clients.staff(Role.MANAGER)
    first = course(manager, "City driving", 500)
    record = admit(manager, "Returning learner", categories=[CATEGORY], course_id=first["id"])
    sid = record["student"]["id"]
    student = clients.sign_in(activate_walk_in(clients, manager, sid))
    root = f"{API}/students/{sid}"
    docs = f"{root}/documents"
    s = SimpleNamespace(manager=manager, student=student, id=sid, docs=docs)
    checked(student.post(f"{COURSES}/enrolments", json={"student_id": sid, "course_id": first["id"]}), 409)
    for kind in ("identity", "address"):
        proof(student, manager, docs, kind)
    licence = f"{root}/licensing"
    application = checked(manager.post(licence, json={"kind": "learner", "category": CATEGORY}))
    path = f"{licence}/{application['id']}"
    checked(manager.put(f"{path}/submission", json={"external_reference": uuid4().hex}))
    now = datetime.now(SCHOOL)
    checked(manager.post(f"{path}/appointments", json={
        "starts_at": (now - timedelta(days=2)).isoformat(), "location": "Test centre",
    }))
    checked(manager.put(f"{path}/result", json={"attempt_number": 1, "outcome": "passed"}))
    checked(manager.put(f"{path}/licence", json={
        "document_id": proof(student, manager, docs, "learner_licence"),
        "number": f"LL-{sid}", "valid_from": now.date().isoformat(),
        "valid_until": (now.date() + timedelta(days=60)).isoformat(),
    }))
    s.original, invoice = purchase(s, first)
    pay(s, invoice, 500)
    assert balance(s) == (1, 0, 0)
    return s


def test_returning_learner_reuses_verified_records(learner):
    s = learner
    before = checked(s.student.get(s.docs))
    assert not before["missing"]
    assert {doc["kind"] for doc in before["documents"] if doc["status"] == "verified"} == {
        "identity", "address", "learner_licence",
    }
    second = course(s.manager, "Highway driving", 800, lesson_count=2)
    eligibility = checked(s.student.get(f"{COURSES}/{second['id']}/eligibility", params={"student_id": s.id}))
    assert eligibility["eligible"]
    enrolment, invoice = purchase(s, second)
    assert balance(s) == (1, 0, 0)
    pay(s, invoice, 800)
    assert balance(s) == (3, 0, 0)
    assert checked(s.student.get(s.docs)) == before
    history = checked(s.student.get(f"{COURSES}/enrolments"))
    assert history == [enrolment, s.original]
    assert enrolment["course_id"] != s.original["course_id"]


def test_extra_practice_after_exhaustion_without_mastery(learner, clients, monkeypatch):  # noqa: F811
    s = learner
    coach = clients.staff(Role.INSTRUCTOR)
    instructor_id = coach.account["operations_id"]
    checked(s.manager.post(f"{API}/instructors", json={
        "id": instructor_id, "qualifications": "A", "categories": [CATEGORY],
        "weekdays": list(range(7)), "opens": "06:00", "closes": "20:00",
    }))
    vehicle = checked(s.manager.post(f"{API}/fleet/vehicles", json={
        "category": CATEGORY, "plate": uuid4().hex[:10].upper(),
    }), 201)
    route = checked(s.manager.post(f"{API}/routes", json={
        "name": "Town", "categories": [CATEGORY], "pickups": ["School"], "dropoffs": ["Town"],
        "distance_km": 5, "duration_minutes": 40, "difficulty": "beginner",
    }))
    start = (datetime.now(SCHOOL) + timedelta(days=2)).replace(hour=10, minute=0, second=0, microsecond=0)
    slot = {
        "category": CATEGORY, "kind": "practical", "instructor_id": instructor_id,
        "vehicle_id": vehicle["id"], "route_id": route["id"], "pickup": "School", "dropoff": "Town",
        "start_at": start.isoformat(), "end_at": (start + timedelta(minutes=45)).isoformat(),
    }
    lesson = checked(s.student.post(BOOKINGS, json=slot), 201)
    assert balance(s) == (0, 1, 0)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return current.astimezone(tz)

    with monkeypatch.context() as patch:
        patch.setattr(scheduling, "datetime", Clock)
        for status, current in (("attended", start), ("completed", start + timedelta(minutes=45))):
            checked(coach.patch(f"{BOOKINGS}/{lesson['id']}/status", json={"status": status}))
    assert balance(s) == (0, 0, 1)
    rubrics = checked(coach.get(f"{API}/assessments/rubrics", params={"vehicle_category": CATEGORY}))
    checked(coach.post(f"{API}/assessments/lessons", json={
        "lesson_id": str(lesson["id"]), "student_id": str(s.id), "vehicle_category": CATEGORY,
        "objectives": "Safe turns", "feedback": "Keep practising turns.",
        "test_recommendation": "needs_more_practice",
        "skill_ratings": [{"rubric_item_id": row["id"], "score": 1} for row in rubrics],
    }), 201)
    readiness = f"{API}/assessments/students/{s.id}/readiness"
    result = checked(s.student.get(readiness))
    assert result["assessed_lessons_count"] == 1 and result["overall_mastery_pct"] == 20
    assert not result["is_recommended_for_driving_test"]
    slot.update(start_at=(start + timedelta(days=1)).isoformat(),
                end_at=(start + timedelta(days=1, minutes=45)).isoformat())
    assert "credits" in checked(s.student.post(BOOKINGS, json=slot), 409)["error"]["message"]
    extra = course(s.manager, "Extra practice", 200, additional=True, pricing_unit="per_lesson", lesson_count=2)
    _, invoice = purchase(s, extra)
    assert "credits" in checked(s.student.post(BOOKINGS, json=slot), 409)["error"]["message"]
    pay(s, invoice, 400)
    assert balance(s) == (2, 0, 1)
    checked(s.student.post(BOOKINGS, json=slot), 201)
    assert balance(s) == (1, 1, 1)
    assert checked(s.student.get(readiness)) == result
