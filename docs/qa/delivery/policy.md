# School policy integration contract

Register `app.modules.scheduling.policy.router` under `/api/v1` and render the default export of `frontend/src/app/SchoolPolicy.jsx` with `{ user, request }` as in Operations. `GET /scheduling/policy` is available to manager and staff; `PUT /scheduling/policy` is manager-only and replaces the complete policy. `get_policy(db)` returns the persisted singleton or an unsaved default object; reading does not commit. The caller owns transaction boundaries.

Fields are `car_minutes`, `scooter_minutes`, `refresher_minutes`, `car_capacity`, `scooter_capacity`, `turnaround_minutes`, `opens`, `closes`, `cancellation_minutes`, `emergency_vehicle_ids`, `emergency_instructor_ids`, `travel_before_minutes`, and `travel_after_minutes`. Times are local school times. Reserve IDs identify existing vehicles and instructors; empty lists clear reserves. Travel buffers are minutes before and after a lesson. The scheduling service must explicitly consume these values; this module does not change booking behavior.

Defaults are 45/30/60 lesson minutes, capacities 3/1, turnaround 0, hours 06:00–20:00, cancellation notice 180 minutes, empty reserve lists, and zero travel buffers. Durations must be 1–1440 minutes; capacities 1–100; turnaround and travel buffers 0–1440; cancellation 0–10080. Opening must precede closing on the same day. Reserve IDs must be positive, unique and present at save time. Invalid values return 422; unauthorised roles return 403. The API uses the existing active operations-profile and password-change dependencies. A simultaneous first save may return 409 and should be retried after reloading.

## Delivery and verification

- `backend/app/modules/scheduling/policy.py`: singleton model, validation, `get_policy`, and router.
- `backend/migrations/versions/v3_policy.py`: creates/drops `school_policy`, descending from `v3_delivery`.
- `frontend/src/app/SchoolPolicy.jsx`: manager edit form and staff read-only view; `user.role` is the normalized Operations role and `request` is the Operations request function.
- `backend/tests/test_school_policy.py`: SQLite defaults, persistence, role checks, validation and migration upgrade/downgrade.
- Run from `backend`: `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 ../.venv/bin/python -m pytest tests/test_school_policy.py -q` (3 passed). JSX bundling checked with `frontend/node_modules/.bin/esbuild`.

Manual integration checks after registration and applying the migration: open the policy screen as a manager, change values and reserve IDs and save, reload and confirm persistence; open as staff and verify fields are read-only; verify students and instructors receive 403; try invalid hours and unknown IDs. No external database or demo was accessed.

## Integration limitations

The owner must mount the router, add the page to Operations navigation, import the policy module in Alembic metadata setup for future autogeneration, and integrate `get_policy` into scheduling and cancellation workflows. Existing scheduling settings and booking behavior are unchanged. Reserve lists are JSON references validated on save, not foreign keys; deleting a resource later can leave a stale ID. PUT replaces the full record without version checks, so concurrent updates to an existing policy are last-write-wins. This is a single school-wide policy, with no overnight opening window. API-level HTTP integration and browser interaction were not exercised; the focused tests invoke route functions directly because TestClient stalled in this environment.
