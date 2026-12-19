# Home-stop verification evidence

## Delivered

Students request a home stop for their own future confirmed lesson. Staff see its time, instructor, vehicle and route, and submit the displayed timetable context when approving. A stale or missing context is rejected. Approval locks the booking, conditionally transitions the pending request, and writes the address to the booking pickup or drop-off in the same transaction. Existing booking timetable views therefore read that address; their Maps link is generated from those booking fields when a route and both stops exist. The private route itinerary endpoint also generates a Maps link from the actual booking. An approval never changes a completed, cancelled, attended, or already started lesson.

Request and itinerary endpoints restrict students to their own bookings, instructors to their currently assigned booking and student, and staff/management to their normal roles. Request records retain their review and original address. Staff can revoke a future lesson's home approvals; this clears matching approved stops and retains the requests as revoked. Approval validity checks compare reviewed student, assignment, route, vehicle, category and times against the current booking and check the actual stop. Legacy approvals without a reviewed context require a new review.

## Scheduling handoff and limitations

Scheduling is intentionally unchanged. In each transaction that changes a booking's time, student, instructor, vehicle, route, category, kind, or its stops, first lock the booking row and call `app.modules.routes.service.revoke_home_approvals_for_booking(db, booking)` **before** modifying it. The helper does not commit and revokes both approved home stops; obtain fresh review requests after the change. It deliberately leaves historical lessons untouched. Scheduling must also reject home addresses passed through ordinary manual-stop validation and apply the existing `validate_home_request` check whenever accepting a home stop. Re-check authorization across every scheduling, dashboard, export, and family consumer before deployment because the verified address is now stored in booking fields.

Until that handoff is wired, a changed booking can retain its old home address in the ordinary scheduling timetable and Maps even though the routes validation and itinerary endpoint detect a stale approval. A change away and back can also restore snapshot equality; the helper must be called on every change. Consequently automatic revocation and private visibility across all consumers are **not yet guaranteed**. No pre-booking flow is provided. Maps links send the address to Google when opened; coordinates are not substituted for the approved address. Missing route or opposite stop can prevent the existing timetable from producing a Maps link.

Review serializes on the booking row on databases supporting `SELECT FOR UPDATE`; a conditional request update also prevents two decisions on one pending request. SQLite does not provide equivalent row locking. Concurrent review of different requests and the scheduling handoff require PostgreSQL integration tests; no external database was accessed. Revocation retains review data but does not currently record the revoking actor or timestamp.

`v3_homeverify` has `down_revision = v2_assurance` as requested and declares `depends_on = v3_routeplus`, ensuring the existing route-plus table exists first without changing that migration. The shared graph has multiple heads and still needs a separately owned merge. Migration upgrade/downgrade was not run against PostgreSQL.

## Local verification

- `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=. ../.venv/bin/pytest -q tests/test_homeverify.py` (from `backend`): 2 passed on in-memory SQLite. Covers timetable confirmation, booked address and Maps origin, authorization, stale assignment, revocation rollback, and historical protection.
- `npm run build` (from `frontend`): passed.
- `PYTHONPATH=. ../.venv/bin/alembic heads` (from `backend`): recognizes the dependency and reports multiple shared heads.
- Existing `tests/test_routeplus.py` fails because it approves with the old API payload without `reviewed_context`; clients and that shared test must be updated to the new explicit confirmation contract. It was not edited because this task owns new regression tests only.
- The concurrency behavior has not been exercised with simultaneous PostgreSQL transactions, and HTTP-level integration has not been tested.
