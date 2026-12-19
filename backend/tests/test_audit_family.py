"""Persistent PostgreSQL admission and family workflow variations from SPEC sections 4 to 6."""
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from test_family_admissions import (
    API, Role, SessionLocal, activate_walk_in, admit, checked, clients, make_course,
    make_vehicle, pytestmark, random_phone,
)
from app.modules.scheduling.models import Booking


def test_two_desks_same_walk_in(clients):
    managers = [clients.staff(Role.MANAGER), clients.staff(Role.TECHNICAL_STAFF)]
    phone = random_phone()
    barrier = Barrier(2)

    def create(index):
        barrier.wait(timeout=10)
        return managers[index].post(f"{API}/students/admissions", json={
            "name": "Same Visitor", "phone": phone if index else f"+91 {phone[:5]}-{phone[5:]}",
            "categories": ["four_wheeler"], "path": "direct",
        }).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(create, [0, 1])) == [201, 409]
    result = checked(managers[0].get(f"{API}/students/lookup", params={"q": phone}))
    assert len(result["learners"]) == 1


def test_invalid_second_category_rolls_back_lead_and_profile(clients):
    manager = clients.staff(Role.MANAGER)
    phone = random_phone()
    lead = checked(manager.post(f"{API}/enquiries", json={
        "name": "Both Courses", "phone": phone, "source": "referral",
    }), 201)
    wrong = make_course("two_wheeler")
    result = manager.post(f"{API}/students/admissions", json={
        "name": lead["name"], "phone": phone, "path": "direct",
        "categories": ["two_wheeler", "four_wheeler"], "enquiry_id": lead["id"],
        "courses": [{"category": cat, "course_id": wrong} for cat in ["two_wheeler", "four_wheeler"]],
    })
    assert result.status_code == 409
    assert not checked(manager.get(f"{API}/students/lookup", params={"q": phone}))["learners"]
    assert checked(manager.get(f"{API}/enquiries/{lead['id']}"))["status"] == "open"


def test_same_category_trial_approval_counts_against_original_lead(clients):
    manager = clients.staff(Role.MANAGER)
    phone = random_phone()
    lead = checked(manager.post(f"{API}/enquiries", json={
        "name": "Trial Conversion", "phone": phone, "source": "phone",
    }), 201)
    student = admit(manager, lead["name"], phone=phone, path="trial", enquiry_id=lead["id"])["student"]
    registration = student["registrations"][0]
    other_lead = checked(manager.post(f"{API}/enquiries", json={
        "name": "Other Trial", "phone": phone, "source": "walk_in",
    }), 201)
    admit(manager, other_lead["name"], phone=phone, path="trial", categories=("four_wheeler",),
          enquiry_id=other_lead["id"], student_id=student["id"])
    vehicle = make_vehicle()
    now = datetime.now(UTC)
    with SessionLocal() as db:
        booking = Booking(student_id=student["id"], vehicle_id=vehicle, category="two_wheeler",
                          kind="trial", status="completed", start_at=now-timedelta(hours=2),
                          end_at=now-timedelta(hours=1))
        db.add(booking)
        db.commit()
        booking_id = booking.id
    path = f"{API}/students/{student['id']}/registrations/{registration['id']}"
    checked(manager.post(path + "/convert", json={"booking_id": booking_id}))
    approved = checked(manager.post(path + "/review", json={"status": "approved", "course_id": make_course()}))
    assert approved["registrations"][0]["status"] == "approved"
    updated = checked(manager.get(f"{API}/enquiries/{lead['id']}"))
    assert updated["converted_student_id"] == student["id"]
    assert updated["trial_converted_at"]
    assert updated["converted_kind"] == "enrolment"
    assert checked(manager.get(f"{API}/enquiries/{other_lead['id']}"))["converted_kind"] == "trial"


def test_signature_rejects_interrupted_png_upload(clients):
    manager = clients.staff(Role.MANAGER)
    sid = admit(manager, "Interrupted Signature")["student"]["id"]
    form = checked(manager.get(f"{API}/students/enrolment-form"))
    path = f"{API}/students/{sid}/enrolment-signatures"
    response = manager.post(path, json={
        "form_version": form["version"], "signer_relation": "self", "signer_name": "Interrupted Signature",
        "signature_data_url": "data:image/png;base64," + b64encode(b"\x89PNG\r\n\x1a\n").decode(),
    })
    assert response.status_code == 422
    assert checked(manager.get(path)) == []


def test_photo_requirement_rejects_pdf(clients):
    manager = clients.staff(Role.MANAGER)
    sid = admit(manager, "Photo Applicant")["student"]["id"]
    path = f"{API}/students/{sid}/documents"
    result = manager.post(path, data={"kind": "photo"}, files={"file": ("proof.pdf", b"%PDF-1.7", "application/pdf")})
    assert result.status_code in (415, 422)
    assert checked(manager.get(path))["documents"] == []


@pytest.mark.parametrize("source", ["phone", "website", "walk_in", "whatsapp", "parent"])
def test_enquiry_source_retained_for_reporting(clients, source):
    manager = clients.staff(Role.MANAGER)
    result = checked(manager.post(f"{API}/enquiries", json={
        "name": "Channel Test", "phone": random_phone(), "source": source,
    }), 201)
    assert result["source"] == source


def test_suspension_blocks_existing_session_after_reactivation(clients):
    manager = clients.staff(Role.MANAGER)
    sid = admit(manager, "Old Session")["student"]["id"]
    email = activate_walk_in(clients, manager, sid)
    learner = clients.sign_in(email)
    uid = checked(learner.get(f"{API}/auth/me"))["id"]
    path = f"{API}/auth/directory/{uid}"
    checked(manager.patch(path, json={"active": False}))
    checked(manager.patch(path, json={"active": True}))
    assert learner.get(f"{API}/students/me").status_code == 401
    assert clients.sign_in(email).get(f"{API}/students/me").status_code == 200


@pytest.mark.parametrize("fmt", ["JPEG", "PNG"])
def test_photo_is_readable_and_preserves_original_bytes(clients, fmt):
    from image_samples import sample_image
    manager = clients.staff(Role.MANAGER)
    sid = admit(manager, "Photo Applicant")["student"]["id"]
    path = f"{API}/students/{sid}/documents"
    raw = sample_image(fmt)
    row = checked(manager.post(path, data={"kind": "photo"}, files={
        "file": (f"portrait.{fmt.lower()}", raw, f"image/{fmt.lower()}"),
    }), 201)
    assert manager.get(f"{path}/{row['id']}/file").content == raw
