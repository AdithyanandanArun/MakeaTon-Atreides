"""Follow an onboarding course request through approval, invoicing and payment."""

from decimal import Decimal

import test_family_admissions as family
from test_family_admissions import API, Role, checked, random_phone

pytestmark = family.pytestmark
clients = family.clients


def test_matching_course_choice_and_extra_lesson_payment(clients):
    learner = clients.staff(Role.STUDENT)
    staff = clients.staff(Role.ADMINISTRATOR)
    student_id = learner.account["operations_id"]
    checked(learner.put(f"{API}/students/me/setup", json={
        "age": 23, "phone": random_phone(), "address": "QA address", "category": "four_wheeler",
        "both": False, "has_learner_licence": False, "pickup": "School", "dropoff": "School",
        "instructor": "any", "transmission": None, "windows": [],
    }))
    endpoint = f"{API}/students/me/course-options"
    result = checked(learner.get(endpoint))
    assert Decimal(result["extra_lesson_price"]) == Decimal("450.00")
    assert [group["category"] for group in result["groups"]] == ["four_wheeler"]
    courses = {row["name"]: row for row in result["groups"][0]["courses"]}
    for name, amount in (("Car Learner", "7500"), ("Car + Licence", "10500")):
        assert Decimal(courses[name]["package_price"]) == Decimal(amount)
        assert courses[name]["lesson_count"] == 20
    refresher = courses["Refresher"]
    assert Decimal(refresher["package_price"]) == Decimal("700")
    assert refresher["unavailable_reasons"]
    assert learner.put(endpoint + "/selection", json={
        "course_id": refresher["id"], "category": "four_wheeler", "extra_lessons": 0,
    }).status_code == 409

    course_id = courses["Car Learner"]["id"]
    choice = {"course_id": course_id, "category": "four_wheeler", "extra_lessons": 2}
    assert learner.put(endpoint + "/selection", json={**choice, "category": "two_wheeler"}).status_code == 422
    record = checked(learner.put(endpoint + "/selection", json=choice))["registrations"][0]
    assert record["status"] == "submitted"
    assert record["requested_course_id"] == course_id and record["requested_extra_lessons"] == 2
    assert checked(learner.put(endpoint + "/selection", json=choice))["registrations"] == [record]

    path = f"{API}/students/{student_id}/registrations/{record['id']}/review"
    checked(staff.post(path, json={"status": "approved", "course_id": course_id}))
    assert learner.put(endpoint + "/selection", json={**choice, "extra_lessons": 3}).status_code == 409
    invoice_data = {
        "student_id": student_id, "course_id": course_id, "registration_id": record["id"],
        "category": "four_wheeler", "additional_lessons": 2,
    }
    invoice = checked(staff.post(f"{API}/billing/invoices", json=invoice_data), 201)
    assert invoice["total_lessons"] == 22
    assert Decimal(invoice["total_amount"]) == Decimal("8400.00")
    assert staff.post(f"{API}/billing/invoices", json=invoice_data).status_code == 409
    checked(staff.post(f"{API}/billing/invoices/{invoice['id']}/payments", json={
        "amount": "8400", "method": "cash", "idempotency_key": f"course-options-{invoice['id']}",
    }), 201)
    overview = checked(learner.get(f"{API}/billing/overview"))
    balance = next(row for row in overview["balances"] if row["category"] == "four_wheeler")
    assert balance["available"] == 22
