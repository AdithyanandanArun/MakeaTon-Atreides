"""Exercise admission, activation, guardian access and enrolment signatures on disposable PostgreSQL.

Covers walk-in admission without a login, one-time activation links, explicit
guardian consent, the scoped parent dashboard, suspension and signature rules.
"""

import base64
import os
import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from image_samples import sample_image
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.db.session import SessionLocal
from app.main import app
from app.modules.courses.models import Course
from app.modules.fleet.models import Vehicle
from app.modules.identity.models import AccountInvitation, OperationsAccount, Role
from app.modules.identity.schemas import Signup
from app.modules.identity.service import create_account
from app.modules.scheduling.models import Booking
from app.modules.students.models import EnrolmentSignature

pytestmark = pytest.mark.skipif(
    os.environ.get("FIRSTGEAR_TEST_POSTGRES") != "1",
    reason="Set FIRSTGEAR_TEST_POSTGRES=1 with DATABASE_URL pointing at a migrated test database.",
)

API = "/api/v1"
PASSWORD = "family test passphrase"
PNG_BYTES = sample_image()
PNG_URL = "data:image/png;base64," + base64.b64encode(PNG_BYTES).decode()
CONSENT = "Guardian consent confirmed at the front desk"


def checked(response, status=200):
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def random_phone() -> str:
    return "9" + "".join(str(secrets.randbelow(10)) for _ in range(9))


def unique_email(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex}@example.com"


def make_course(category: str = "two_wheeler") -> int:
    with SessionLocal() as db:
        course = Course(
            name=f"Course {uuid4().hex[:8]}", category=category, price=Decimal("3500.00"),
            duration_days=60, lesson_count=10, curriculum="Roads", requirements="",
            additional=False, active=True,
        )
        db.add(course)
        db.commit()
        return course.id


def make_vehicle(category: str = "two_wheeler") -> int:
    with SessionLocal() as db:
        vehicle = Vehicle(category=category, plate=uuid4().hex[:10].upper(), active=True)
        db.add(vehicle)
        db.commit()
        return vehicle.id


def make_account(role: Role) -> dict:
    email = unique_email(role.value)
    with SessionLocal() as db:
        account = create_account(db, Signup(email=email, display_name=f"{role.value} tester", password=PASSWORD), role)
        return {"id": str(account.id), "operations_id": account.operations_id, "email": email}


@pytest.fixture
def clients():
    opened: list[TestClient] = []

    def open_client() -> TestClient:
        # Each client gets its own address so per-IP authentication budgets stay independent.
        address = f"10.{secrets.randbelow(250)}.{secrets.randbelow(250)}.{secrets.randbelow(250) + 1}"
        client = TestClient(app, client=(address, 50000))
        opened.append(client)
        return client

    class Clients:
        anonymous = staticmethod(open_client)

        @staticmethod
        def staff(role: Role) -> TestClient:
            account = make_account(role)
            client = open_client()
            checked(client.post(f"{API}/auth/login", json={"email": account["email"], "password": PASSWORD}))
            client.account = account
            return client

        @staticmethod
        def sign_in(email: str) -> TestClient:
            client = open_client()
            checked(client.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}))
            return client

    yield Clients
    for client in opened:
        client.close()


def admit(manager, name: str, *, phone: str | None = None, course_id: int | None = None,
          categories=("two_wheeler",), **extra):
    payload = {"name": name, "phone": phone or random_phone(), "path": "direct",
               "categories": list(categories), **extra}
    if course_id is not None:
        payload["courses"] = [{"category": categories[0], "course_id": course_id}]
    return checked(manager.post(f"{API}/students/admissions", json=payload), 201)


def activate_walk_in(clients, manager, student_id: int, email: str | None = None) -> str:
    """Issue a link to a walk-in learner, activate it and return the new login email."""
    issued = checked(manager.post(f"{API}/students/{student_id}/activation-invitation",
                                  json={"email": email}), 201)
    address = email or unique_email("walk-in")
    checked(clients.anonymous().post(f"{API}/auth/invitations/{issued['token']}/activate",
                                     json={"email": address, "password": PASSWORD}), 201)
    return address


def test_walk_in_admission_reuses_profile_and_refuses_duplicates(clients):
    manager = clients.staff(Role.MANAGER)
    course = make_course("two_wheeler")
    name = f"Walk In {uuid4().hex[:6]}"
    phone = random_phone()
    created = admit(manager, name, phone=phone, course_id=course)
    assert created["created_profile"] is True
    student = created["student"]
    assert student["account_id"] is None
    assert student["registrations"][0]["status"] == "approved"
    assert student["registrations"][0]["course_id"] == course

    formatted = f"+91 {phone[:5]}-{phone[5:]}"
    duplicate = manager.post(f"{API}/students/admissions", json={
        "name": "Someone Else", "phone": formatted, "path": "direct", "categories": ["four_wheeler"],
    })
    assert duplicate.status_code == 409

    found = checked(manager.get(f"{API}/students/lookup", params={"q": formatted}))
    assert [row["id"] for row in found["learners"]] == [student["id"]]
    assert found["learners"][0]["has_account"] is False
    by_name = checked(manager.get(f"{API}/students/lookup", params={"q": name}))
    assert by_name["learners"][0]["id"] == student["id"]

    reused = checked(manager.post(f"{API}/students/admissions", json={
        "name": "Ignored Name", "phone": formatted, "path": "direct", "categories": ["four_wheeler"],
        "student_id": student["id"],
    }), 201)
    assert reused["created_profile"] is False
    assert {row["category"] for row in reused["student"]["registrations"]} == {"two_wheeler", "four_wheeler"}
    assert manager.post(f"{API}/students/admissions", json={
        "name": name, "phone": phone, "path": "direct", "categories": ["two_wheeler"], "student_id": student["id"],
    }).status_code == 409

    listed = checked(manager.get(f"{API}/students", params={"search": name}))
    assert [row["id"] for row in listed["items"]] == [student["id"]]

    assert manager.post(f"{API}/students/admissions", json={
        "name": name, "phone": random_phone(), "path": "trial", "categories": ["two_wheeler"],
        "courses": [{"category": "two_wheeler", "course_id": course}],
    }).status_code == 422
    learner = clients.sign_in(activate_walk_in(clients, manager, student["id"]))
    assert checked(learner.get(f"{API}/students/me"))["id"] == student["id"]
    assert learner.post(f"{API}/students/admissions", json={
        "name": name, "phone": random_phone(), "path": "direct", "categories": ["two_wheeler"],
    }).status_code == 403


def test_activation_link_lets_walk_in_learner_choose_their_own_login_once(clients):
    manager = clients.staff(Role.MANAGER)
    admitted = admit(manager, "Activate Me")
    student_id = admitted["student"]["id"]
    issued = checked(manager.post(f"{API}/students/{student_id}/activation-invitation", json={}), 201)
    assert "password" not in issued and len(issued["token"]) == 43

    anonymous = clients.anonymous()
    preview = checked(anonymous.get(f"{API}/auth/invitations/{issued['token']}"))
    assert preview["purpose"] == "student"
    assert preview["display_name"] == "Activate Me"
    assert preview["email"] is None

    email = unique_email("learner")
    activated = checked(anonymous.post(f"{API}/auth/invitations/{issued['token']}/activate",
                                       json={"email": email, "password": PASSWORD}), 201)
    assert activated["role"] == "student"
    assert anonymous.post(f"{API}/auth/invitations/{issued['token']}/activate",
                          json={"email": unique_email("again"), "password": PASSWORD}).status_code == 404
    assert anonymous.get(f"{API}/auth/invitations/not-a-real-token").status_code == 404

    learner = clients.sign_in(email)
    assert checked(learner.get(f"{API}/students/me"))["id"] == student_id
    assert manager.post(f"{API}/students/{student_id}/activation-invitation", json={}).status_code == 409


def test_activation_links_are_superseded_expired_and_email_bound(clients):
    manager = clients.staff(Role.MANAGER)
    student_id = admit(manager, "Link Rules")["student"]["id"]
    anonymous = clients.anonymous()
    first = checked(manager.post(f"{API}/students/{student_id}/activation-invitation", json={}), 201)
    second = checked(manager.post(f"{API}/students/{student_id}/activation-invitation", json={}), 201)
    assert anonymous.get(f"{API}/auth/invitations/{first['token']}").status_code == 404

    with SessionLocal() as db:
        db.execute(update(AccountInvitation).where(AccountInvitation.id == second["id"])
                   .values(expires_at=datetime.now(UTC) - timedelta(days=1)))
        db.commit()
    assert anonymous.get(f"{API}/auth/invitations/{second['token']}").status_code == 404

    pinned = unique_email("pinned")
    third = checked(manager.post(f"{API}/students/{student_id}/activation-invitation",
                                 json={"email": pinned}), 201)
    assert checked(anonymous.get(f"{API}/auth/invitations/{third['token']}"))["email"] == pinned
    assert anonymous.post(f"{API}/auth/invitations/{third['token']}/activate",
                          json={"email": unique_email("other"), "password": PASSWORD}).status_code == 409
    checked(anonymous.post(f"{API}/auth/invitations/{third['token']}/activate",
                           json={"email": pinned.upper(), "password": PASSWORD}), 201)


def test_guardian_invitation_activates_parent_and_shows_only_scoped_progress(clients):
    manager = clients.staff(Role.MANAGER)
    course = make_course("two_wheeler")
    child = admit(manager, "Child Learner", course_id=course)["student"]
    unrelated = admit(manager, "Unrelated Learner")["student"]
    vehicle_id = make_vehicle("two_wheeler")
    now = datetime.now(UTC)
    with SessionLocal() as db:
        db.add(Booking(student_id=child["id"], vehicle_id=vehicle_id, category="two_wheeler", kind="practical",
                       status="confirmed", start_at=now + timedelta(days=2), end_at=now + timedelta(days=2, hours=1)))
        db.add(Booking(student_id=child["id"], vehicle_id=vehicle_id, category="two_wheeler", kind="practical",
                       status="completed", start_at=now - timedelta(days=2), end_at=now - timedelta(days=2, hours=-1)))
        db.commit()

    invite = checked(manager.post(f"{API}/students/{child['id']}/guardian-invitations", json={
        "display_name": "Parent Person", "phone": random_phone(), "relation": "mother", "consent_note": CONSENT,
    }), 201)
    assert invite["link"]["activated"] is False
    assert invite["link"]["authorized_by"] == "staff"
    parent_email = unique_email("parent")
    checked(clients.anonymous().post(f"{API}/auth/invitations/{invite['invitation']['token']}/activate",
                                     json={"email": parent_email, "password": PASSWORD}), 201)
    parent = clients.sign_in(parent_email)
    assert checked(parent.get(f"{API}/auth/me"))["role"] == "parent"

    payer = checked(parent.get(f"{API}/auth/me"))["operations_id"]
    issued = checked(manager.post(f"{API}/billing/invoices", json={
        "student_id": child["id"], "course_id": course, "payer_id": payer,
        "payer_name": "Parent & Family",
    }), 201)
    document = f"{API}/students/parent/children/{child['id']}/invoices/{issued['id']}/document.pdf"
    assert parent.get(document).content.startswith(b"%PDF")
    assert parent.get(document.replace(f"/children/{child['id']}/", f"/children/{unrelated['id']}/")).status_code == 404
    children = checked(parent.get(f"{API}/students/parent/children"))
    assert [row["student_id"] for row in children] == [child["id"]]
    dashboard = checked(parent.get(f"{API}/students/parent/children/{child['id']}"))
    assert dashboard["display_name"] == "Child Learner"
    assert dashboard["relation"] == "mother"
    assert dashboard["completed_sessions"]["practical"] == 1
    assert [row["status"] for row in dashboard["registrations"]] == ["approved"]
    assert len(dashboard["upcoming_sessions"]) == 1
    assert set(dashboard["upcoming_sessions"][0]) == {"id", "kind", "category", "start_at", "end_at", "status"}
    assert "phone" not in dashboard and "pickup" not in str(dashboard)

    assert parent.get(f"{API}/students/parent/children/{unrelated['id']}").status_code == 404
    assert parent.get(f"{API}/students/{child['id']}").status_code == 404
    assert parent.get(f"{API}/students/me").status_code == 403
    assert parent.get(f"{API}/students/{child['id']}/documents").status_code == 404
    assert parent.get(f"{API}/auth/directory").status_code == 403
    assert parent.get(f"{API}/auth/accounts").status_code == 403

    assert manager.delete(f"{API}/students/{child['id']}/guardians/{invite['link']['id']}").status_code == 204
    assert parent.get(document).status_code == 404
    assert checked(parent.get(f"{API}/students/parent/children")) == []
    assert parent.get(f"{API}/students/parent/children/{child['id']}").status_code == 404


def test_learner_authorizes_guardian_and_can_revoke_it(clients):
    manager = clients.staff(Role.MANAGER)
    student_id = admit(manager, "Authorizing Learner")["student"]["id"]
    learner = clients.sign_in(activate_walk_in(clients, manager, student_id))
    parent_account = make_account(Role.PARENT)

    link = checked(learner.post(f"{API}/students/me/guardians", json={
        "parent_email": parent_account["email"], "relation": "father",
    }), 201)
    assert link["authorized_by"] == "student" and link["activated"] is True
    assert learner.post(f"{API}/students/me/guardians", json={
        "parent_email": parent_account["email"], "relation": "father",
    }).status_code == 409
    assert learner.post(f"{API}/students/me/guardians", json={
        "parent_email": "missing-guardian@example.com", "relation": "other",
    }).status_code == 409

    parent = clients.sign_in(parent_account["email"])
    assert [row["student_id"] for row in checked(parent.get(f"{API}/students/parent/children"))] == [student_id]
    assert checked(learner.get(f"{API}/students/me/guardians"))[0]["status"] == "active"

    assert learner.delete(f"{API}/students/me/guardians/{link['id']}").status_code == 204
    assert checked(parent.get(f"{API}/students/parent/children")) == []
    relinked = checked(learner.post(f"{API}/students/me/guardians", json={
        "parent_email": parent_account["email"], "relation": "father",
    }), 201)
    assert relinked["id"] == link["id"]
    assert len(checked(parent.get(f"{API}/students/parent/children"))) == 1

    assert manager.post(f"{API}/students/{student_id}/guardians", json={
        "parent_email": parent_account["email"], "relation": "father", "consent_note": "too short",
    }).status_code == 422
    assert manager.post(f"{API}/students/{student_id}/guardians", json={
        "parent_email": parent_account["email"], "relation": "father", "consent_note": CONSENT,
    }).status_code == 409
    assert manager.delete(f"{API}/students/{student_id}/guardians/{link['id']}").status_code == 204
    restored = checked(manager.post(f"{API}/students/{student_id}/guardians", json={
        "parent_email": parent_account["email"], "relation": "father", "consent_note": CONSENT,
    }), 201)
    assert restored["authorized_by"] == "staff" and restored["consent_note"] == CONSENT


def test_directory_search_and_suspension_keep_learner_history(clients):
    manager = clients.staff(Role.MANAGER)
    technical = clients.staff(Role.TECHNICAL_STAFF)
    student_id = admit(manager, "Suspended Learner")["student"]["id"]
    email = activate_walk_in(clients, manager, student_id)
    learner = clients.sign_in(email)
    account_id = checked(learner.get(f"{API}/auth/me"))["id"]

    found = checked(manager.get(f"{API}/auth/directory", params={"q": email, "role": "student"}))
    assert [row["id"] for row in found["items"]] == [account_id]
    assert checked(technical.get(f"{API}/auth/directory", params={"q": email}))["total"] == 1
    assert learner.get(f"{API}/auth/directory").status_code == 403

    suspended = checked(manager.patch(f"{API}/auth/directory/{account_id}", json={"active": False}))
    assert suspended["active"] is False
    assert learner.get(f"{API}/students/me").status_code == 401
    assert clients.anonymous().post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}).status_code == 401
    assert checked(manager.get(f"{API}/students/{student_id}"))["account_id"] == account_id

    staff_id = manager.account["id"]
    assert manager.patch(f"{API}/auth/directory/{staff_id}", json={"active": False}).status_code == 404
    checked(manager.patch(f"{API}/auth/directory/{account_id}", json={"active": True}))
    assert clients.sign_in(email).get(f"{API}/students/me").status_code == 200


def test_enrolment_signatures_record_signer_identity_and_form_version(clients):
    manager = clients.staff(Role.MANAGER)
    student_id = admit(manager, "Signing Learner")["student"]["id"]
    learner = clients.sign_in(activate_walk_in(clients, manager, student_id))
    form = checked(learner.get(f"{API}/students/enrolment-form"))
    assert form["version"] == "2026-01" and len(form["sha256"]) == 64

    base = {"form_version": form["version"], "signer_name": "Signing Learner", "signature_data_url": PNG_URL}
    own = checked(learner.post(f"{API}/students/{student_id}/enrolment-signatures", json=base), 201)
    assert own["signer_relation"] == "self"
    assert own["form_sha256"] == form["sha256"]
    assert own["recorded_by_name"] == "Signing Learner"
    assert learner.post(f"{API}/students/{student_id}/enrolment-signatures",
                        json={**base, "signature_data_url": "data:image/jpeg;base64,AAAA"}).status_code == 422
    assert learner.post(f"{API}/students/{student_id}/enrolment-signatures",
                        json={**base, "form_version": "1999-01"}).status_code == 422
    assert manager.post(f"{API}/students/{student_id}/enrolment-signatures", json=base).status_code == 422
    witnessed = checked(manager.post(f"{API}/students/{student_id}/enrolment-signatures",
                                     json={**base, "signer_relation": "self"}), 201)
    assert witnessed["recorded_by_name"] == "manager tester"

    parent_account = make_account(Role.PARENT)
    checked(learner.post(f"{API}/students/me/guardians",
                         json={"parent_email": parent_account["email"], "relation": "mother"}), 201)
    parent = clients.sign_in(parent_account["email"])
    as_parent = checked(parent.post(f"{API}/students/{student_id}/enrolment-signatures",
                                    json={**base, "signer_name": "Parent Signer"}), 201)
    assert as_parent["signer_relation"] == "parent"

    stranger = clients.sign_in(make_account(Role.PARENT)["email"])
    assert stranger.post(f"{API}/students/{student_id}/enrolment-signatures", json=base).status_code == 404
    assert stranger.get(f"{API}/students/{student_id}/enrolment-signatures").status_code == 404

    listed = checked(learner.get(f"{API}/students/{student_id}/enrolment-signatures"))
    assert sorted(row["signer_relation"] for row in listed) == ["parent", "self", "self"]
    image = learner.get(f"{API}/students/{student_id}/enrolment-signatures/{own['id']}/image")
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert image.content == PNG_BYTES
    with SessionLocal() as db:
        assert db.get(EnrolmentSignature, own["id"]).form_sha256 == form["sha256"]


def test_enquiry_lead_moves_from_trial_to_enrolment_with_one_profile(clients):
    technical = clients.staff(Role.TECHNICAL_STAFF)
    manager = make_account(Role.MANAGER)
    phone = random_phone()
    since = datetime.now(UTC) - timedelta(seconds=1)
    lead = checked(technical.post(f"{API}/enquiries", json={
        "name": "Lead Person", "phone": phone, "source": "phone", "vehicle_preference": "two_wheeler",
        "licence_status": "none", "timing_preference": "Weekday mornings", "assigned_to_id": manager["operations_id"],
    }), 201)
    assert lead["assigned_to_id"] == manager["operations_id"]
    assert lead["vehicle_preference"] == "two_wheeler"
    assert technical.post(f"{API}/enquiries", json={
        "name": "Bad Owner", "phone": random_phone(), "source": "phone",
        "assigned_to_id": make_account(Role.PARENT)["operations_id"],
    }).status_code == 422

    trial = checked(technical.post(f"{API}/students/admissions", json={
        "name": "Lead Person", "phone": phone, "path": "trial", "categories": ["two_wheeler"],
        "enquiry_id": lead["id"],
    }), 201)
    student_id = trial["student"]["id"]
    after_trial = checked(technical.get(f"{API}/enquiries/{lead['id']}"))
    assert after_trial["status"] == "converted" and after_trial["converted_kind"] == "trial"
    assert after_trial["trial_converted_at"] is not None
    assert technical.post(f"{API}/students/admissions", json={
        "name": "Lead Person", "phone": phone, "path": "direct", "categories": ["two_wheeler"],
        "student_id": student_id,
    }).status_code == 409

    enrolled = checked(technical.post(f"{API}/students/admissions", json={
        "name": "Lead Person", "phone": phone, "path": "direct", "categories": ["four_wheeler"],
        "student_id": student_id, "enquiry_id": lead["id"],
    }), 201)
    assert enrolled["created_profile"] is False
    after_enrolment = checked(technical.get(f"{API}/enquiries/{lead['id']}"))
    assert after_enrolment["converted_kind"] == "enrolment"
    assert after_enrolment["converted_student_id"] == student_id

    funnel = checked(technical.get(f"{API}/enquiries/conversions/funnel", params={
        "since": since.isoformat(), "until": (datetime.now(UTC) + timedelta(minutes=5)).isoformat(),
    }))
    assert funnel["trial_to_enrolment"]["numerator"] >= 1
    assert funnel["trial_to_enrolment"]["denominator"] >= funnel["trial_to_enrolment"]["numerator"]
    assert technical.get(f"{API}/enquiries/conversions/funnel", params={
        "since": datetime.now(UTC).isoformat(), "until": (datetime.now(UTC) - timedelta(days=1)).isoformat(),
    }).status_code == 422


def test_link_follows_the_profile_email_and_refuses_a_conflicting_one(clients):
    manager = clients.staff(Role.MANAGER)
    profile_email = unique_email("admitted")
    student_id = admit(manager, "Email Bound", phone=random_phone())["student"]["id"]
    with SessionLocal() as db:
        profile = db.get(OperationsAccount, student_id)
        profile.email = profile_email
        db.commit()
    assert manager.post(f"{API}/students/{student_id}/activation-invitation",
                        json={"email": unique_email("other")}).status_code == 409
    issued = checked(manager.post(f"{API}/students/{student_id}/activation-invitation", json={}), 201)
    anonymous = clients.anonymous()
    assert checked(anonymous.get(f"{API}/auth/invitations/{issued['token']}"))["email"] == profile_email
    assert anonymous.post(f"{API}/auth/invitations/{issued['token']}/activate",
                          json={"email": unique_email("wrong"), "password": PASSWORD}).status_code == 409
    checked(anonymous.post(f"{API}/auth/invitations/{issued['token']}/activate",
                           json={"email": profile_email, "password": PASSWORD}), 201)


def test_shared_phone_never_merges_learners_silently(clients):
    manager = clients.staff(Role.MANAGER)
    shared = random_phone()
    first = admit(manager, "Sibling One", phone=shared)["student"]["id"]
    second = checked(manager.post(f"{API}/students/admissions", json={
        "name": "Sibling Two", "phone": shared, "path": "direct", "categories": ["two_wheeler"],
        "allow_duplicate_phone": True,
    }), 201)["student"]["id"]
    assert first != second

    lead = checked(manager.post(f"{API}/enquiries", json={
        "name": "Sibling Three", "phone": shared, "source": "walk_in",
    }), 201)
    ambiguous = manager.post(f"{API}/enquiries/{lead['id']}/convert", json={"kind": "trial"})
    assert ambiguous.status_code == 409
    chosen = checked(manager.post(f"{API}/enquiries/{lead['id']}/convert",
                                  json={"kind": "trial", "student_id": second}))
    assert chosen["converted_student_id"] == second

    other_lead = checked(manager.post(f"{API}/enquiries", json={
        "name": "Parent Enquiry", "phone": shared, "source": "phone",
    }), 201)
    separate = checked(manager.post(f"{API}/enquiries/{other_lead['id']}/convert",
                                    json={"kind": "enrolment", "create_new": True}))
    assert separate["converted_student_id"] not in {first, second}
    assert manager.post(f"{API}/enquiries/{other_lead['id']}/convert",
                        json={"kind": "enrolment", "student_id": first, "create_new": True}).status_code == 422
    assert manager.post(f"{API}/students/admissions", json={
        "name": "Third", "phone": shared, "path": "direct", "categories": ["two_wheeler"],
    }).status_code == 409


def test_trial_lookup_tracks_only_matching_bookings(clients):
    manager = clients.staff(Role.MANAGER)
    student = admit(manager, "Trial Learner", path="trial", categories=["two_wheeler", "four_wheeler"])["student"]
    paths = {r["category"]: f"{API}/students/{student['id']}/registrations/{r['id']}" for r in student["registrations"]}
    path = paths["two_wheeler"] + "/trial"
    assert manager.get(path).json() is None
    assert clients.staff(Role.STUDENT).get(path).status_code == 403
    vehicle = make_vehicle("two_wheeler")
    start = datetime.now(UTC) + timedelta(days=1)
    with SessionLocal() as db:
        booking = Booking(student_id=student["id"], vehicle_id=vehicle, category="two_wheeler",
                          kind="trial", status="confirmed", start_at=start, end_at=start + timedelta(minutes=30))
        db.add(booking)
        db.commit()
        booking_id = booking.id
        assert checked(manager.get(path))["id"] == booking_id
        assert manager.get(paths["four_wheeler"] + "/trial").json() is None
        for status in ("cancelled", "no_show", "attended", "completed"):
            booking.status = status
            db.commit()
            found = checked(manager.get(path))
            if status in ("cancelled", "no_show"):
                assert found is None
            else:
                assert found["status"] == status
    converted = checked(manager.post(paths["two_wheeler"] + "/convert", json={"booking_id": booking_id}))
    assert {r["category"]: r["status"] for r in converted["registrations"]} == {
        "two_wheeler": "submitted", "four_wheeler": "trial_requested",
    }
    assert manager.get(path).status_code == 409
