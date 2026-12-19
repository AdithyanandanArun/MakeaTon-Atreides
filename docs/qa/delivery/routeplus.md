# Route plus delivery evidence

## Delivered

`v3_routeplus` descends from `v2_assurance` and adds nullable ordered route pins and booking-linked home-service requests. Existing route names and pickup/drop-off arrays remain the manual selection path. Pins are ordered in the route editor and link to a map; suggestions rank pins by straight-line distance when coordinates are supplied, or match stop names locally when an address is supplied. Neither location nor address is sent to a geocoder. Empty searches list pinned stops.

Students can request pickup or drop-off for their own active existing lesson. Managers and staff review requests. The route home-service timetable includes booking times; student, staff and the lesson's current assigned instructor can see the associated private address. Parents and other instructors/students cannot access these records through this router. This is separate from the existing scheduling timetable.

## Scheduling integration required

Scheduling is intentionally unchanged. Before accepting a home pickup or drop-off on an existing booking, call `app.modules.routes.service.validate_home_request(db, request_id, booking_id=booking.id, student_id=booking.student_id, kind='pickup')` (or `kind='dropoff'`) inside the booking transaction. Use the returned record's address as the verified location; never trust an address supplied separately. Apply this check again on changes and prevent a home address from passing the ordinary manual-stop validation without the approved request. Only allow the booking's authorized actors to see it. Integrate the route home-service timetable into the scheduling timetable with the same current-booking authorization. The current request model requires a booking ID, so pre-booking requests need a separate design before home locations can participate in initial availability/booking. Approval alone does not change a booking or its itinerary.

## Verification and gaps

- `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONPATH=. ../.venv/bin/pytest -q tests/test_routeplus.py` from `backend` exercises SQLite route pin ordering, suggestions, review, timetable visibility and helper validation.
- `npm run build` in `frontend` passed.
- HTTP TestClient tests could not run in this environment: the installed Python 3.14/AnyIO portal hangs entering TestClient; focused service-level SQLite tests were used instead. No external database was accessed.
- The UI accepts coordinates and opens map pins; it does not offer interactive map-click pin placement or address geocoding. Address search matches stop names only. Distances are straight-line, not driving distance.
- Migration has not been applied to PostgreSQL or exercised through the full shared migration graph. Other v3 branches exist and require a separately owned merge revision. Review transitions are not serialized against simultaneous reviewers. No notification, cancellation, expiry, or approval revocation flow is included.
