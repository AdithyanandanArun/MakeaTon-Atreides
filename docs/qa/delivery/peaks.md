# Monday peak scheduling

`backend/tests/test_monday_peak.py` runs 15 simultaneous practical booking requests for 7:00 a.m. Monday in Asia/Kolkata against a dedicated PostgreSQL database. The fixture contains 12 cars (one reserved for maintenance), 10 coaches (one unavailable due to sickness), and 15 learners with one credit each. Each request explicitly selects one of the nine available coaches; six pairs compete for the same coach. Licensing eligibility is stubbed so this exercise isolates scheduling and credit reservation.

The run produced nine confirmed bookings and six conflicts. It verifies unique learner, coach, and car allocations, exclusion of the maintenance car and sick coach, one reservation per confirmed booking, unchanged credits for rejected learners, later availability, and six waiting-list entries. An explicit attempt to book the sick coach returns 409. This is a service-level concurrency test, not an HTTP or production load test; it does not measure throughput or exercise automatic coach selection.

Run with PostgreSQL `btree_gist` installed in a dedicated database ending in `_test`:

```sh
PYTHONPATH=backend SCHEDULING_TEST_DATABASE_URL="$TEST_DATABASE_URL" .venv/bin/python -m pytest backend/tests/test_monday_peak.py -q
```

Verified: 1 passed using isolated `fg_peak_tera_test` PostgreSQL database.
