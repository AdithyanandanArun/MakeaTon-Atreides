# Shared seats verification

Shared sessions and migration have not been implemented. Existing booking resource exclusions still prevent shared seats; concurrency and migration verification remain outstanding.

Cancellation boundary: `DATABASE_URL=sqlite:////tmp/fg_seats_test.db TEST_DATABASE_URL=sqlite:////tmp/fg_seats_test.db SCHEDULING_TEST_DATABASE_URL=sqlite:////tmp/fg_seats_test.db ../.venv/bin/python -m pytest tests/test_seats_cancellation_policy.py -q` from `backend`: 3 passed. This is a unit test, not a database or concurrency test. The settings API still exposes the legacy configurable late-cancellation field even though student cancellation now uses three hours.
