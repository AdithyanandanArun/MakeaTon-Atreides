from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.modules.identity.models import OperationsAccount
from app.modules.students.models import Student
from app.modules.fleet.models import Vehicle
from app.modules.instructors.api import MatchingPreference, MatchingWindow, _student_access, router
from app.modules.instructors.matching import rank_suggestions
from app.modules.instructors.models import (Instructor, InstructorShift, InstructorAvailabilityBlock,
    InstructorMatchingProfile, StudentMatchingPreference, VehicleTransmission)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    for model in (OperationsAccount, Student, Vehicle, Instructor, InstructorShift,
                  InstructorAvailabilityBlock, InstructorMatchingProfile,
                  StudentMatchingPreference, VehicleTransmission):
        model.__table__.create(engine)
    with Session(engine) as session:
        session.add_all([OperationsAccount(id=n, name=str(n), role="instructor", active=True) for n in (1, 2)])
        session.add_all([Instructor(id=n, qualifications="qualified", categories=["four_wheeler"],
            weekdays=[0], opens="06:00", closes="20:00", leave=[], active=True) for n in (1, 2)])
        session.add_all([InstructorShift(instructor_id=n, weekday=0, opens=time(9), closes=time(12), active=True) for n in (1, 2)])
        session.add_all([Vehicle(id=n, category="four_wheeler", plate=str(n), active=True) for n in (10, 11, 12)])
        session.add_all([VehicleTransmission(vehicle_id=10, transmission="automatic"),
                         VehicleTransmission(vehicle_id=11, transmission="manual"),
                         InstructorMatchingProfile(instructor_id=1, woman=True),
                         StudentMatchingPreference(student_id=99, transmission="automatic", woman_instructor=True,
                            windows=[{"weekday": 0, "opens": "09:00", "closes": "10:00"}])])
        session.commit()
        yield session
    engine.dispose()


def test_rank_preferences_and_absence(db):
    start = datetime(2026, 1, 5, 4, 0, tzinfo=UTC)  # 09:30 school time
    end = start + timedelta(minutes=30)
    rows = rank_suggestions(db, 99, "four_wheeler", start, end, [10, 11, 12])
    assert (rows[0]["instructor_id"], rows[0]["vehicle_id"], rows[0]["requires_approval"]) == (1, 10, False)
    assert next(r for r in rows if r["instructor_id"] == 1 and r["vehicle_id"] == 12)["mismatches"] == ["transmission_unknown"]
    db.add(InstructorAvailabilityBlock(instructor_id=1, start_at=start, end_at=end, reason="sick"))
    db.commit()
    assert {r["instructor_id"] for r in rank_suggestions(db, 99, "four_wheeler", start, end, [10])} == {2}
    assert "time_window" in rank_suggestions(db, 99, "four_wheeler", end, end + timedelta(minutes=30), [10])[0]["mismatches"]


def test_validation_and_authorization():
    with pytest.raises(ValueError):
        MatchingWindow(weekday=0, opens="12:00", closes="09:00")
    with pytest.raises(ValueError):
        MatchingPreference(transmission="other")
    _student_access(SimpleNamespace(role="student", id=2), 2)
    with pytest.raises(HTTPException) as exc:
        _student_access(SimpleNamespace(role="student", id=2), 3)
    assert exc.value.status_code == 403
    assert any(route.path == "/instructors/matching/suggestions" for route in router.routes)


def test_migration_upgrade_and_downgrade():
    import importlib
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import inspect

    migration = importlib.import_module("migrations.versions.v3_matching")
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            migration.upgrade()
            assert {"student_matching_preferences", "instructor_matching_profiles", "matching_vehicle_transmissions"}.issubset(inspect(connection).get_table_names())
            migration.downgrade()
            assert "student_matching_preferences" not in inspect(connection).get_table_names()
    engine.dispose()
