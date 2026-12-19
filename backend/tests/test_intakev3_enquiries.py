"""Enquiry intake v3: search, manual contact logging, provider imports and history (SQLite, no external services)."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.main  # noqa: F401  (registers every model so create_all/drop_all see all foreign-key targets)
from app.api.dependencies import operations_user as current_user
from app.db.base import Base
from app.db.session import get_db
from app.modules.enquiries import service
from app.modules.enquiries.api import router
from app.modules.enquiries.models import Enquiry, EnquiryEvent, EnquiryExternalRef
from app.modules.identity.models import OperationsAccount as Account


@pytest.fixture
def intake():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        desk = Account(name="Desk Manager", email="desk@example.test", role="manager", active=True)
        session.add(desk)
        session.commit()
        desk_id = desk.id

    def database_override():
        with factory() as session:
            yield session

    def user_override():
        with factory() as session:
            return session.get(Account, desk_id)

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = database_override
    app.dependency_overrides[current_user] = user_override
    try:
        yield TestClient(app), factory, desk_id
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def lead(client, name="Priya Nair", phone="+91 98765 43210", **extra):
    response = client.post("/enquiries", json={"name": name, "phone": phone, "source": "phone", **extra})
    assert response.status_code == 201, response.text
    return response.json()


def ids(client, query):
    response = client.get("/enquiries", params={"q": query})
    assert response.status_code == 200
    return {item["id"] for item in response.json()["items"]}


def kinds(client, enquiry_id):
    page = client.get(f"/enquiries/{enquiry_id}/history").json()
    return [item["kind"] for item in page["items"]]


# --- search -------------------------------------------------------------------------------------------------

def test_search_finds_by_name_email_and_phone_in_any_format(intake):
    client, _, _ = intake
    priya = lead(client, email="Priya.Nair@Example.com")
    other = lead(client, "Ravi Kumar", "080-5550-1111")
    assert ids(client, "priya") == {priya["id"]}
    assert ids(client, "nair@example.COM") == {priya["id"]}
    assert ids(client, "9876543210") == {priya["id"]}
    assert ids(client, "98765 43210") == {priya["id"]}
    assert ids(client, "+91-98765-43210") == {priya["id"]}
    assert ids(client, "+44 9876543210") == {priya["id"]}  # a different country code still finds the last ten digits
    assert ids(client, "0805550") == {other["id"]}
    assert ids(client, "nobody") == set()


def test_search_treats_wildcards_literally(intake):
    client, _, _ = intake
    lead(client)
    lead(client, "Ravi Kumar", "080-5550-1111")
    assert ids(client, "%") == set()
    assert ids(client, "_") == set()
    assert ids(client, "  ") == ids(client, "")  # blank search is no filter


def test_search_follows_phone_edits(intake):
    client, _, _ = intake
    created = lead(client)
    assert client.patch(f"/enquiries/{created['id']}", json={"phone": "070 1234 5678"}).status_code == 200
    assert ids(client, "9876543210") == set()
    assert ids(client, "7012345678") == {created["id"]}


def test_matches_endpoint_finds_same_person_by_phone_or_email(intake):
    client, _, _ = intake
    created = lead(client, email="priya@example.com")
    found = client.get("/enquiries/matches", params={"phone": "09876543210"}).json()
    assert [item["id"] for item in found] == [created["id"]]
    found = client.get("/enquiries/matches", params={"email": "PRIYA@example.com"}).json()
    assert [item["id"] for item in found] == [created["id"]]
    assert client.get("/enquiries/matches", params={"phone": "09876543210", "exclude_id": created["id"]}).json() == []
    assert client.get("/enquiries/matches").json() == []
    assert client.get("/enquiries/matches", params={"phone": "98765 11111"}).json() == []


# --- manual logging and history -------------------------------------------------------------------------------

def test_manual_channel_logging_builds_a_full_history(intake):
    client, _, desk_id = intake
    created = lead(client, notes="Wants weekday mornings")
    first = client.get(f"/enquiries/{created['id']}/history").json()["items"][0]
    assert (first["kind"], first["channel"], first["direction"]) == ("created", "call", "inbound")
    assert first["actor_id"] == desk_id and first["actor_name"] == "Desk Manager"

    callback = (datetime.now(timezone.utc) + timedelta(days=1)).replace(microsecond=0)
    logged = client.post(f"/enquiries/{created['id']}/contacts", json={
        "channel": "whatsapp", "direction": "outbound", "outcome": "sent", "summary": " Sent the fee sheet ",
        "follow_up_at": callback.isoformat(),
    })
    assert logged.status_code == 201, logged.text
    assert logged.json()["summary"] == "Sent the fee sheet"
    assert logged.json()["actor_name"] == "Desk Manager"
    assert client.get(f"/enquiries/{created['id']}").json()["follow_up_at"].startswith(callback.isoformat()[:19])

    client.patch(f"/enquiries/{created['id']}", json={"notes": "Prefers two wheelers", "vehicle_preference": "two_wheeler"})
    client.patch(f"/enquiries/{created['id']}", json={"status": "closed", "closed_reason": "Joined elsewhere"})
    client.patch(f"/enquiries/{created['id']}", json={"status": "open"})
    history = client.get(f"/enquiries/{created['id']}/history").json()
    assert [item["kind"] for item in history["items"]] == ["reopened", "closed", "updated", "contact", "created"]
    assert history["total"] == 5
    updated = history["items"][2]["details"]["changes"]
    assert updated["notes"] == ["Wants weekday mornings", "Prefers two wheelers"]
    assert history["items"][1]["summary"] == "Joined elsewhere"
    page_two = client.get(f"/enquiries/{created['id']}/history", params={"page": 2, "page_size": 2}).json()
    assert [item["kind"] for item in page_two["items"]] == ["updated", "contact"]


def test_contact_logging_validation(intake):
    client, _, _ = intake
    created = lead(client)
    path = f"/enquiries/{created['id']}/contacts"
    ok = {"channel": "call", "direction": "inbound", "summary": "Rang about weekend batches"}
    assert client.post(path, json={**ok, "summary": "   "}).status_code == 422
    assert client.post(path, json={**ok, "channel": "telegram"}).status_code == 422
    assert client.post(path, json={**ok, "occurred_at": "2030-01-01T10:00:00"}).status_code == 422
    future = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    assert client.post(path, json={**ok, "occurred_at": future}).status_code == 422
    assert client.post("/enquiries/9999/contacts", json=ok).status_code == 404
    assert client.get("/enquiries/9999/history").status_code == 404
    assert client.post(path, json=ok).status_code == 201

    client.patch(f"/enquiries/{created['id']}", json={"status": "closed"})
    soon = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    assert client.post(path, json={**ok, "follow_up_at": soon}).status_code == 409
    assert client.post(path, json=ok).status_code == 201  # a closed lead can still have a conversation logged


def test_conversion_and_status_changes_outside_the_api_are_recorded(intake):
    client, factory, _ = intake
    converted = lead(client)
    assert client.post(f"/enquiries/{converted['id']}/convert", json={"kind": "trial"}).status_code == 200
    history = client.get(f"/enquiries/{converted['id']}/history").json()["items"]
    assert history[0]["kind"] == "converted"
    assert history[0]["details"]["converted_kind"] == "trial"
    assert client.patch(f"/enquiries/{converted['id']}", json={"notes": "x"}).status_code == 409

    # Trial approval/admission mutate the row directly; the history must still follow.
    with factory() as session:
        row = session.get(Enquiry, converted["id"])
        row.converted_kind = "enrolment"
        session.commit()
        direct = Enquiry(name="Walk In", phone="555 0199 123", source="walk_in")
        session.add(direct)
        session.commit()
        direct.status = "closed"
        direct.closed_reason = "Not interested"
        session.commit()
        direct_id = direct.id
    assert [i["kind"] for i in client.get(f"/enquiries/{converted['id']}/history").json()["items"]][:2] == [
        "converted", "converted"]
    assert kinds(client, direct_id) == ["closed"]


def test_staff_only(intake):
    client, factory, _ = intake
    created = lead(client)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[current_user] = lambda: type("Instructor", (), {"id": 8, "role": "instructor"})()
    other = TestClient(app)
    body = {"channel": "call", "direction": "inbound", "summary": "x"}
    assert other.get(f"/enquiries/{created['id']}/history").status_code == 403
    assert other.post(f"/enquiries/{created['id']}/contacts", json=body).status_code == 403
    assert other.get("/enquiries/matches", params={"phone": "98765"}).status_code == 403
    assert other.get("/enquiries/imports/providers").status_code == 403
    assert other.post("/enquiries/imports", json={"provider": "generic", "records": [{}]}).status_code == 403


# --- provider imports -------------------------------------------------------------------------------------------

WEBSITE = {"submission_id": "web-1", "full_name": "Meera Das", "phone": "98450 11223",
           "email": "meera@example.com", "message": "Need a car course", "campaign": "diwali",
           "submitted_at": "2026-12-01T09:30:00Z"}


def run_import(client, provider, records):
    response = client.post("/enquiries/imports", json={"provider": provider, "records": records})
    assert response.status_code == 200, response.text
    return response.json()


def test_website_import_creates_one_lead_with_provider_history_and_is_replay_safe(intake):
    client, factory, _ = intake
    first = run_import(client, "website_form", [WEBSITE])
    assert (first["created"], first["duplicates"], first["rejected"]) == (1, 0, 0)
    enquiry_id = first["rows"][0]["enquiry_id"]
    saved = client.get(f"/enquiries/{enquiry_id}").json()
    assert (saved["source"], saved["source_detail"], saved["notes"]) == ("website", "diwali", "Need a car course")

    replay = run_import(client, "website_form", [WEBSITE])
    assert (replay["created"], replay["duplicates"]) == (0, 1)
    assert replay["rows"][0]["status"] == "duplicate_reference" and replay["rows"][0]["enquiry_id"] == enquiry_id
    assert client.get("/enquiries").json()["total"] == 1
    items = client.get(f"/enquiries/{enquiry_id}/history").json()["items"]
    assert len(items) == 1 and items[0]["provider"] == "website_form" and items[0]["external_id"] == "web-1"
    assert items[0]["occurred_at"].startswith("2026-12-01T09:30:00")


def test_same_person_from_another_provider_joins_the_open_enquiry(intake):
    client, factory, _ = intake
    created = lead(client, "Meera Das", "+91 98450 11223")
    result = run_import(client, "whatsapp", [
        {"message_id": "wamid.1", "wa_id": "919845011223", "profile_name": "Meera", "text": "Hi, fees?",
         "timestamp": "1767225600"},
    ])
    row = result["rows"][0]
    assert row["status"] == "duplicate_contact" and row["enquiry_id"] == created["id"]
    assert client.get("/enquiries").json()["total"] == 1
    history = client.get(f"/enquiries/{created['id']}/history").json()["items"]
    imported = next(item for item in history if item["kind"] == "import")  # dated by the message, not the import
    assert imported["channel"] == "whatsapp" and imported["summary"] == "Hi, fees?"
    assert imported["occurred_at"].startswith("2026-01-01T00:00:00")
    assert imported["details"]["linked_to_existing"] is True

    again = run_import(client, "whatsapp", [{"message_id": "wamid.1", "wa_id": "919845011223", "text": "Hi, fees?"}])
    assert again["rows"][0]["status"] == "duplicate_reference"
    assert len(client.get(f"/enquiries/{created['id']}/history").json()["items"]) == 2

    # Same email, different number, other provider.
    mail = run_import(client, "generic", [{"external_id": "r1", "name": "M Das", "phone": "99999 00000",
                                           "email": "x@example.com"}])
    assert mail["created"] == 1
    joined = run_import(client, "website_form", [{"id": "w9", "name": "M", "phone": "88888 77777",
                                                  "email": "X@EXAMPLE.com"}])
    assert joined["rows"][0]["status"] == "duplicate_contact" and joined["rows"][0]["enquiry_id"] == mail["rows"][0]["enquiry_id"]


def test_duplicates_within_a_batch_and_after_closing(intake):
    client, _, _ = intake
    rows = [
        {"external_id": "a", "name": "Kiran", "phone": "90000 11111"},
        {"external_id": "b", "name": "Kiran R", "phone": "+91 90000-11111"},
        {"external_id": "a", "name": "Kiran", "phone": "90000 11111"},
        {"external_id": "c", "name": "Other", "phone": "91111 22222"},
    ]
    result = run_import(client, "generic", rows)
    assert [r["status"] for r in result["rows"]] == ["created", "duplicate_contact", "duplicate_reference", "created"]
    assert client.get("/enquiries").json()["total"] == 2
    first_id = result["rows"][0]["enquiry_id"]

    client.patch(f"/enquiries/{first_id}", json={"status": "closed"})
    later = run_import(client, "generic", [{"external_id": "d", "name": "Kiran", "phone": "90000 11111"}])
    assert later["rows"][0]["status"] == "created" and later["rows"][0]["enquiry_id"] != first_id


def test_rejected_rows_do_not_stop_the_batch_and_bad_email_is_dropped(intake):
    client, _, _ = intake
    result = run_import(client, "generic", [
        {"external_id": "1", "name": "No Phone"},
        {"external_id": "2", "name": "Short", "phone": "12"},
        {"external_id": "3", "phone": "98000 00001"},
        {"external_id": "4", "name": "Typo Email", "phone": "98000 00002", "email": "not-an-email", "source": "referral"},
        {"external_id": ["bad"], "name": "Derived Id", "phone": "98000 00003", "received_at": "2026-01-01T00:00:00"},
    ])
    assert [r["status"] for r in result["rows"]] == ["rejected", "rejected", "rejected", "created", "created"]
    assert (result["created"], result["rejected"]) == (2, 3)
    assert result["rows"][3]["warnings"] == ["Ignored an invalid email address."]
    typo = client.get(f"/enquiries/{result['rows'][3]['enquiry_id']}").json()
    assert typo["email"] is None and typo["source"] == "referral"

    replay = run_import(client, "generic", [{"external_id": ["bad"], "name": "Derived Id", "phone": "98000 00003",
                                             "received_at": "2026-01-01T00:00:00"}])
    assert replay["rows"][0]["status"] == "duplicate_reference"
    assert client.get("/enquiries").json()["total"] == 2


def test_meta_lead_ads_and_whatsapp_adapters(intake):
    client, _, _ = intake
    meta = run_import(client, "meta_lead_ads", [{
        "leadgen_id": "L1", "campaign_name": "Winter batch", "created_time": "2026-12-02T10:00:00+0000",
        "field_data": [{"name": "full_name", "values": ["Tara Joseph"]}, {"name": "phone_number", "values": ["+919000000042"]},
                       {"name": "email", "values": ["tara@example.com"]}],
    }, {"leadgen_id": "L2", "field_data": "broken"}])
    assert [r["status"] for r in meta["rows"]] == ["created", "rejected"]
    tara = client.get(f"/enquiries/{meta['rows'][0]['enquiry_id']}").json()
    assert (tara["source"], tara["source_detail"], tara["name"], tara["phone"]) == (
        "social_media", "Winter batch", "Tara Joseph", "+919000000042")
    wa = run_import(client, "whatsapp", [{"id": "m1", "from": "919000000099", "text": "Hello"}])
    created = client.get(f"/enquiries/{wa['rows'][0]['enquiry_id']}").json()
    assert (created["source"], created["name"]) == ("whatsapp", "919000000099")


def test_import_request_validation_and_provider_list(intake):
    client, _, _ = intake
    assert client.post("/enquiries/imports", json={"provider": "unknown", "records": [{}]}).status_code == 422
    assert client.post("/enquiries/imports", json={"provider": "generic", "records": []}).status_code == 422
    assert client.post("/enquiries/imports", json={"provider": "generic", "records": [{}] * 201}).status_code == 422
    providers = client.get("/enquiries/imports/providers").json()
    assert {p["key"] for p in providers} == {"website_form", "whatsapp", "meta_lead_ads", "generic"}


def test_concurrent_import_race_resolves_to_the_winning_record(intake, monkeypatch):
    client, factory, desk_id = intake
    winner = run_import(client, "generic", [{"external_id": "r", "name": "Race", "phone": "97000 00000"}])
    enquiry_id = winner["rows"][0]["enquiry_id"]
    real = service._existing_ref
    calls = {"n": 0}

    def blind_first_lookup(db, provider, external_id):
        calls["n"] += 1
        return None if calls["n"] == 1 else real(db, provider, external_id)

    monkeypatch.setattr(service, "_existing_ref", blind_first_lookup)
    monkeypatch.setattr(service, "find_matches", lambda *a, **k: [])
    with factory() as session:
        result = service.import_leads(session, "generic", [{"external_id": "r", "name": "Race", "phone": "97000 00000"}], desk_id)
    assert result["rows"][0]["status"] == "duplicate_reference" and result["rows"][0]["enquiry_id"] == enquiry_id
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Enquiry)) == 1
        assert session.scalar(select(func.count()).select_from(EnquiryExternalRef)) == 1


def test_external_reference_is_unique_in_the_database(intake):
    _, factory, _ = intake
    with factory() as session:
        enquiry = Enquiry(name="A", phone="55501", source="other")
        session.add(enquiry)
        session.commit()
        session.add_all([EnquiryExternalRef(provider="p", external_id="1", enquiry_id=enquiry.id),
                         EnquiryExternalRef(provider="p", external_id="1", enquiry_id=enquiry.id)])
        with pytest.raises(IntegrityError):
            session.commit()


# --- PostgreSQL: concurrent imports (needs a migrated database whose name ends in _test) ----------------------

def test_postgres_concurrent_imports_create_one_lead():
    import os
    import secrets
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from sqlalchemy import delete, inspect as sa_inspect

    url = os.environ.get("TEST_DATABASE_URL", "")
    if not url.startswith("postgresql") or not url.split("?")[0].endswith("_test"):
        pytest.skip("Set TEST_DATABASE_URL to a migrated PostgreSQL database whose name ends in _test.")
    engine = create_engine(url)
    if "enquiry_external_refs" not in sa_inspect(engine).get_table_names():
        pytest.skip("Run `alembic upgrade v3_intakev3` on the test database first.")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    tag = secrets.token_hex(6)
    digits = "9" + "".join(str(secrets.randbelow(10)) for _ in range(9))
    formats = [digits, f"+91 {digits[:5]}-{digits[5:]}", "0" + digits]
    barrier = Barrier(6)

    def run(index):
        barrier.wait(timeout=10)
        record = {"external_id": f"{tag}-same" if index < 3 else f"{tag}-{index}", "name": f"Race {tag}",
                  "phone": formats[index % 3]}
        with factory() as session:
            return service.import_leads(session, "generic", [record], None)["rows"][0]["status"]

    try:
        with ThreadPoolExecutor(6) as pool:
            outcomes = list(pool.map(run, range(6)))
        assert outcomes.count("created") == 1
        assert set(outcomes) <= {"created", "duplicate_contact", "duplicate_reference"}
        with factory() as session:
            matches = session.scalars(select(Enquiry).where(Enquiry.name == f"Race {tag}")).all()
            assert len(matches) == 1
    finally:
        with factory() as session:
            found = session.scalars(select(Enquiry.id).where(Enquiry.name == f"Race {tag}")).all()
            session.execute(delete(EnquiryEvent).where(EnquiryEvent.enquiry_id.in_(found)))
            session.execute(delete(EnquiryExternalRef).where(EnquiryExternalRef.enquiry_id.in_(found)))
            session.execute(delete(Enquiry).where(Enquiry.id.in_(found)))
            session.commit()
        engine.dispose()
