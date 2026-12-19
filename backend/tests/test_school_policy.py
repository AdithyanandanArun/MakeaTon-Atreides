from datetime import time
from importlib import import_module
from types import SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

from app.modules.fleet.models import Vehicle
from app.modules.scheduling.policy import PolicyValues, SchoolPolicy, get_policy, read_policy, router, update_policy


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    SchoolPolicy.__table__.create(engine)
    Vehicle.__table__.create(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE instructors (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql("INSERT INTO instructors (id) VALUES (7)")
        conn.exec_driver_sql("INSERT INTO vehicles (id, category, active, plate) VALUES (5, 'four_wheeler', 1, 'TEST')")
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_defaults_without_write_and_persistence(db):
    policy = get_policy(db)
    assert (policy.car_minutes, policy.scooter_minutes, policy.refresher_minutes) == (45, 30, 60)
    assert (policy.car_capacity, policy.scooter_capacity, policy.opens, policy.closes) == (3, 1, time(6), time(20))
    assert (policy.turnaround_minutes, policy.cancellation_minutes, policy.travel_before_minutes, policy.travel_after_minutes) == (0, 180, 0, 0)
    assert db.scalar(select(SchoolPolicy)) is None
    values = PolicyValues.model_validate(policy).model_dump()
    values.update(car_minutes=50, emergency_vehicle_ids=[5], emergency_instructor_ids=[7], travel_after_minutes=12)
    update_policy(PolicyValues(**values), db, SimpleNamespace(role="manager"))
    db.expire_all()
    assert PolicyValues.model_validate(get_policy(db)).model_dump() == values


def test_authorization_and_validation(db):
    values = PolicyValues.model_validate(get_policy(db)).model_dump()
    assert read_policy(db, SimpleNamespace(role="staff"))
    for role, action in (("staff", "write"), ("student", "read"), ("instructor", "read")):
        with pytest.raises(HTTPException) as error:
            if action == "write":
                update_policy(PolicyValues(**values), db, SimpleNamespace(role=role))
            else:
                read_policy(db, SimpleNamespace(role=role))
        assert error.value.status_code == 403
    for changes in ({"car_minutes": 0}, {"opens": "21:00"}, {"emergency_instructor_ids": [7, 7]}, {"travel_before_minutes": -1}):
        with pytest.raises(ValidationError):
            PolicyValues(**{**values, **changes})
    with pytest.raises(HTTPException) as error:
        update_policy(PolicyValues(**{**values, "emergency_vehicle_ids": [999]}), db, SimpleNamespace(role="manager"))
    assert error.value.status_code == 422
    assert db.scalar(select(SchoolPolicy)) is None
    assert {(route.path, next(iter(route.methods))) for route in router.routes} == {('/scheduling/policy', 'GET'), ('/scheduling/policy', 'PUT')}


def test_migration_roundtrip():
    migration = import_module("migrations.versions.v3_policy")
    assert migration.down_revision == "v3_delivery"
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            assert "school_policy" in inspect(connection).get_table_names()
            migration.downgrade()
            assert "school_policy" not in inspect(connection).get_table_names()
    engine.dispose()


def test_legacy_endpoint_and_school_policy_share_cancellation_cutoff(db):
    from app.modules.scheduling.api import get_settings, put_settings
    from app.modules.scheduling.models import SchedulingSettings
    from app.modules.scheduling.schemas import SchedulingSettingsUpdate

    SchedulingSettings.__table__.create(db.get_bind())
    actor = SimpleNamespace(role="manager")
    form = get_settings(db, actor)
    form["late_cancellation_minutes"] = 210
    put_settings(SchedulingSettingsUpdate(**form), db, actor)
    assert get_policy(db).cancellation_minutes == 210
    policy = get_policy(db)
    policy.cancellation_minutes = 240
    db.commit()
    del form["late_cancellation_minutes"]
    assert put_settings(SchedulingSettingsUpdate(**form), db, actor)["late_cancellation_minutes"] == 240
