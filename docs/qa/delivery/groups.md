# Shared lesson reservations

## Design
- A seat is a `bookings` row, so credits, attendance, cancellation, journey and assessments stay per learner and billing/fleet/reports needed no change. Seats of one session share `bookings.session_id` (the first seat's id; NULL means the row's own id, e.g. fleet test/maintenance blocks).
- Migration `v3_groups` (down_revision `v2_assurance`) adds `session_id`, backfills `session_id = id` (one-participant sessions, IDs preserved) and rebuilds `excl_bookings_instructor_time` / `excl_bookings_vehicle_time` with `COALESCE(session_id, id) WITH <>`: seats of one session may share coach and car, any other overlap is rejected. `excl_bookings_student_time` is unchanged. Downgrade refuses while shared seats are active. It is one more head beside the other v3 migrations; the integrator must join the heads.
- Capacity: car 3 learner seats, scooter 1; refresher (60-minute car), tests and blocks are never shared. `GET /scheduling/sessions` lists open sessions (no other learner is named); `POST /scheduling/sessions/{id}/join` takes a seat. `create_booking` keeps its signature; `BookingCreate.refresher` is optional.
- Last seat: join locks every live seat of the session, then counts on a fresh statement. Rescheduling one seat of a shared lesson is refused (409); a reallocation batch must move every seat together. Cancelling one seat keeps coach and car held and skips the waitlist offer until the last seat leaves. Student cancel under 3 hours consumes that seat's credit (exactly 3 hours is not late); staff cancellation returns it.
- Durations: scooter 30, car 45, refresher 60 minutes (tests still use the setting); school day 06:00-20:00 IST by default. The old `trial/practical_duration_minutes` and `late_cancellation_minutes` settings are exposed but no longer applied.
- UI: "Shared lessons" tab (`OpenLessons.jsx`) with seats left and join; refresher checkbox on the booking form; cancel warning says 3 hours.

## Evidence
Database `fg_groups_test` on localhost:55438 (created for this work; isolated schemas per test, dropped after).
- `tests/test_groups.py` PostgreSQL, 8 passed: seats fill 3 then 409; scooter/refresher not joinable; 30/45/60 lengths and 06:00/20:00 edges; 4 concurrent joiners for 2 free seats yield exactly 2 winners; exclusion SQLSTATE 23P01 for other-session coach/car/student overlap and for a session-less fleet block; per-seat late/school cancel and complete credit ledgers; one-seat cancel keeps coach and car; migration upgrade/downgrade on v2_assurance data preserves ids (`session_id = id`).
- `test_scheduling.py`, `test_seats_cancellation_policy.py`, `test_scheduling_v2.py` pass on SQLite and PostgreSQL. Full SQLite suite: 171 passed, 67 skipped. `npm run build` passes.

## Not verified
- `test_special_scheduling` PostgreSQL fixture errors and `test_operations_postgres` fail on a missing `accounts` table (students.account_id FK from another owner's identity change); `test_audit_booking/returning/testday` need a database migrated with the other v3 migrations (`must_change_password`). Neither touches this change.
- No browser run of the new tab; no load test of the join path beyond the 4-way race.
- `refresher` is inferred from a 60-minute car session rather than stored.
