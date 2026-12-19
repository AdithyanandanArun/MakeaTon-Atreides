# Section 27, case 23 — Saved stops and Google Maps links

**Passed** on isolated PostgreSQL with FastAPI TestClient. The first run of
[the regression test](../../backend/tests/test_audit_maps.py) passed (1 test).
No product failure was observed and no production change was needed.

- A student chose non-default stops. The route preview, booking creation response,
  and a separate booking detail request returned the chosen pickup and drop-off.
- The test parsed each generated Google Maps directions URL and checked its HTTPS
  host, path, API version, origin, destination and three ordered waypoints.
  Accents, Malayalam text, spaces, literal plus signs, query delimiters, percent
  signs and hashes survived decoding without introducing extra fields or fragments.
- Rescheduling retained the stops. After a manager reversed the route checkpoints,
  the assigned instructor saw the new order and original stops in booking detail
  and the booking list. A second student booked different stops on the same route
  and received the corresponding link on creation and reload.

Run from `backend` with `SCHEDULING_TEST_DATABASE_URL` set to a dedicated PostgreSQL
database ending in `_test` with `btree_gist` installed. Run
`python -m pytest -q tests/test_audit_maps.py`. The fixture removes its private
schema after the run.

The test supplies the acting account and opens a fresh database session per request.
It checks the URL locally. Browser actions, device handoff and Google Maps routing
were outside this check.
