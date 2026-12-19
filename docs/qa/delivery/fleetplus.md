# Fleet extensions verification

Code: `backend/app/modules/fleet/plus.py` (registered through `fleet/api.py`), migration `v3_fleetplus` (down_revision `v2_assurance`), UI `frontend/src/app/FleetPlus.jsx` mounted in `Garage.jsx`.

## Behaviour
- **Scores** (`GET /fleet/scores`, staff/manager): four equal-weight (25%) parts — fuel efficiency (km/l from odometer-anchored fuel fills), service adherence (elapsed `next_due` dates met by a later service), running cost per km (fines excluded) and breakdowns per 1000 km. Targets are per category (`GET/PUT /fleet/score-targets`, PUT manager only; defaults used until configured). A part without data is `insufficient_data` with a reason; the overall score is `null` unless all four parts have data. Distance counts only when every driver-log row in the period has odometer readings.
- **Reimbursements** (`/fleet/reimbursements`): instructor (own booking) or staff uploads a PDF/JPEG/PNG receipt linked to an attended/completed booking; vehicle comes from the booking. Managers approve, reject (reason required) or return for correction (reason required); the claimant resubmits. Approval creates exactly one `Expense` plus its `VehicleCost` (so fleet totals and reports agree); `reimburse` records payment. Duplicates: partial unique indexes on receipt SHA-256 and on booking+category+amount+date for non-rejected claims, plus a pre-check. A claimant cannot decide their own claim.
- **Driving turns** (`POST /fleet/turns`, `/turns/{id}/end`): server-validated timestamps, handover closes the running turn at the same instant, one open turn per booking.
- **Fine attribution** (`GET /fleet/fines/{id}/attribution`): `attributed` only when exactly one turn covers the violation and none is within 2 minutes of a boundary; otherwise `uncertain` with candidates (also for booking-only evidence) or `no_evidence`. It suggests; staff still record the decision via the existing resolve endpoint.

## Evidence
Run from `backend` with `DATABASE_URL`, `TEST_DATABASE_URL`, `SCHEDULING_TEST_DATABASE_URL` all set to `sqlite:////tmp/fg_fleetplus_test.db` (private SQLite; no PostgreSQL started, no external DB, `.env` or shared browser used):

`../.venv/bin/python -m pytest tests/test_fleetplus.py tests/test_fleet.py tests/test_audit_vehicle_costs.py -q` → 14 passed.

- `tests/test_fleetplus.py` (5 tests): score weights/targets/permissions/insufficient data; missing-odometer distance; full claim flow incl. duplicate receipt/cost, bad file type, non-owner, correction, resubmit, approve once, one Expense, vehicle total, reimburse; rejection reason and refiling; self-approval blocked; turns, handover, future/ownership checks and attribution (clear, boundary-uncertain, booking-only, no evidence).
- Migration: upgrade applied to a SQLite schema built from the other models, then Alembic `compare_metadata` showed no differences for the three new tables; downgrade ran. Not run against PostgreSQL.
- `npx vite build` in `frontend` succeeded.

## Not verified
- PostgreSQL behaviour (row locks, partial indexes) and the full `alembic upgrade` chain: `alembic heads` currently lists ten `v3_*` heads from parallel work, which another owner must join.
- UI was built but not exercised in a browser.
- `tests/test_audit_testday.py` needs a PostgreSQL `*_test` URL and errors here before reaching any code; not caused by this change.
