import test_family_admissions as family
from test_family_admissions import (
    API,
    Role,
    SessionLocal,
    activate_walk_in,
    admit,
    checked,
    random_phone,
)

from app.modules.scheduling.preferences import SlotPreferences

pytestmark = family.pytestmark
clients = family.clients
PATH = API + "/students/me/setup"


def payload():
    return {
        "age": 22,
        "address": "14 Lake Road",
        "phone": random_phone(),
        "category": "four_wheeler",
        "both": True,
        "has_learner_licence": True,
        "instructor": "male",
        "transmission": "automatic",
        "pickup": "Gate",
        "dropoff": "School",
        "windows": [{"weekdays": [1, 3], "start": "06:30", "end": "08:30"}],
    }


def test_first_setup(clients):
    student = clients.staff(Role.STUDENT)
    assert not checked(student.get(PATH))["configured"]
    data = payload()
    for bad in [
        {"age": 0},
        {"address": "  "},
        {"phone": "bad"},
        {"route_id": 999999},
        {"student_id": 7},
    ]:
        assert student.put(PATH, json=data | bad).status_code == 422
    assert not checked(student.get(PATH))["configured"]
    saved = checked(student.put(PATH, json=data))
    assert saved["configured"] and saved["instructor"] == "male"
    record = checked(student.get(API + "/students/me"))
    assert record["phone"] == data["phone"] and not record["registrations"]
    assert "address" not in record
    with SessionLocal() as db:
        prefs = SlotPreferences(db, record["id"], [])
        assert "male instructor" in prefs.mismatches(-1, -1, True)
        assert len(prefs.windows) == 2
    assert (
        checked(student.put(PATH, json=data | {"instructor": "female", "windows": []}))[
            "windows"
        ]
        == []
    )
    assert checked(student.get(API + "/students/me"))["id"] == record["id"]
    assert clients.staff(Role.MANAGER).get(PATH).status_code == 403
    assert "address" not in checked(clients.staff(Role.STUDENT).get(PATH))


def test_existing_walkin(clients):
    manager = clients.staff(Role.MANAGER)
    record = admit(manager, "Walk In")["student"]
    student = clients.sign_in(activate_walk_in(clients, manager, record["id"]))
    assert checked(student.get(PATH))["phone"] == record["phone"]
    checked(student.put(PATH, json=payload()))
    assert checked(student.get(API + "/students/me"))["id"] == record["id"]


def test_extended_schedule_is_readable_from_account_settings(clients):
    student = clients.staff(Role.STUDENT)
    windows = [
        {"weekdays": [day], "start": f"{hour:02}:00", "end": f"{hour+1:02}:00"}
        for day in range(5)
        for hour in (7, 12, 16)
    ]
    checked(student.put(PATH, json=payload() | {"windows": windows}))
    assert checked(student.get(API + "/auth/me/booking-preferences"))["windows"] == windows
