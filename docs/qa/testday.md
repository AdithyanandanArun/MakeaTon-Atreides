# Test-day vehicle breakdown

[Section 27, case 29](../../SPEC.md#L539) initially failed on PostgreSQL: the RTO-facing views retained an unavailable vehicle after fleet reassignment. The focused post-fix run of `tests/test_audit_testday.py` passes.

A manager reserved the learner’s training vehicle for a driving test. Licensing linked the confirmed booking to an RTO appointment after checking the learner licence, completed practical and instructor recommendation. A previous failed attempt remains on the application. Staff reported engine failure, which deactivated the vehicle, and assigned an available replacement in the same category.

Before the fix, after reloading committed data, the single confirmed test booking had vehicle 2, but both the application detail and RTO calendar still showed unavailable vehicle 1. The final assertion returned `(1, 1)` instead of `(2, 2)`.

The fleet reassignment handler now updates the vehicle snapshot only on the pending `TestAttempt` linked to that booking, in the same transaction as `Booking.vehicle_id`. The application detail and RTO calendar therefore show the replacement while a prior failed attempt keeps its original result and vehicle.

## Reproduction

From `backend`, set `DATABASE_URL` and `SCHEDULING_TEST_DATABASE_URL` to the disposable local PostgreSQL database `fg_rtoluna_test` on port 55438 with `btree_gist` installed. The fixture creates and removes a private schema.

```sh
export DATABASE_URL=postgresql+psycopg://firstgear:firstgear_local@127.0.0.1:55438/fg_rtoluna_test
export SCHEDULING_TEST_DATABASE_URL="$DATABASE_URL"
../.venv/bin/python -m pytest -q tests/test_audit_testday.py --tb=short
```

This exercises backend operations directly. It does not contact an external RTO or use a browser.
