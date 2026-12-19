# Enquiry intake v3: search, channel logging, provider imports, history

Owner: enquiries backend (`backend/app/modules/enquiries`) and frontend (`frontend/src/features/enquiries`).
Migration: `v3_intakev3` (down_revision `v2_assurance`). Run results are from 2026-12-19.

## What changed

| Area | Behaviour |
| --- | --- |
| Search | `GET /enquiries?q=` matches name, email (case-insensitive) and phone. Phone search ignores spaces, dashes and `+`, and finds a number typed with or without a country code (last ten digits). `%` and `_` are literal. A new `enquiries.phone_digits` column (kept in step by ORM listeners, backfilled by the migration) backs it. |
| Duplicate check | `GET /enquiries/matches?phone=&email=&exclude_id=` returns enquiries for the same person (same phone by the students-module rule, or same email). The form shows these before saving and offers to open their history instead. |
| Manual channel logging | `POST /enquiries/{id}/contacts` records a call, WhatsApp, SMS, email, walk-in or other contact (direction, outcome, summary, optional `occurred_at` and callback). Future-dated contacts (more than 5 minutes ahead) get 422. A callback on a closed or converted lead gets 409. Logging a conversation on a closed lead is allowed. |
| Provider imports | `POST /enquiries/imports` with `provider` (`website_form`, `whatsapp`, `meta_lead_ads`, `generic`) and up to 200 raw records. `GET /enquiries/imports/providers` lists them. Adapters in `providers.py` only parse. |
| De-duplication | (1) `enquiry_external_refs` is unique on (provider, external id), so replaying a record is `duplicate_reference`. A record without a provider id gets a derived hash id. (2) A new record whose phone or email matches an open enquiry is attached to that enquiry's history (`duplicate_contact`) and no second lead is created. (3) Matches against closed or converted leads create a new lead. Each record commits on its own. Rejected rows (no usable phone or name) are reported and do not stop the batch. An invalid email is dropped with a warning. On PostgreSQL an advisory lock per phone and email serializes concurrent batches. A unique-key race falls back to `duplicate_reference`. |
| History | `GET /enquiries/{id}/history` (paged, newest first) holds `created`, `contact`, `import`, `updated`, `closed`, `reopened` and `converted` entries with actor name, provider and details. Status and conversion entries come from a session `before_flush` listener, so admission and trial approval (which edit the row directly) are recorded too. The migration adds a `created` entry to existing enquiries. |
| UI | Lead register: debounced search, "History and contact log" panel per lead (log form plus paged timeline), duplicate warning on the new-lead form, and an "Import leads from a provider" panel (paste or upload JSON, per-row results). |

The router was already registered in `app/api/router.py`, so no router change was needed. No existing endpoint contract changed. `EnquiryRead` is unchanged.

## Results

| Check | Command | Result |
| --- | --- | --- |
| Intake tests | `cd backend && ../.venv/bin/python -m pytest tests/test_intakev3_enquiries.py` | 17 passed (16 on SQLite plus 1 PostgreSQL concurrency test) |
| Existing enquiry and HTTP policy tests | `pytest tests/test_enquiries.py tests/test_intakev3_enquiries.py tests/test_http_policy.py` | 27 passed |
| Migration | `alembic upgrade v2_assurance`, insert a lead, `upgrade v3_intakev3`, `downgrade v2_assurance`, `upgrade v3_intakev3` on `fg_intakev3_test` | OK. The existing lead got `phone_digits=919876543210` and a backfilled `created` entry. |
| PostgreSQL race | 6 threads importing the same person in three phone formats and three identical ids | 1 enquiry created, the rest `duplicate_contact` or `duplicate_reference`. The pytest version cleans up its own rows. |
| Frontend | `node frontend/tests/intakev3_import.mjs`, `vite build --outDir /tmp/intakev3_dist` | Parse test passed. Build passed. |
| Whole backend suite | `pytest` (all three DB URLs set) | 203 passed, 30 skipped, 8 failed (none in enquiries, see below) |

Database: isolated `fg_intakev3_test` on the `firstgearv2-postgres-1` container (port 55438), created for this work. `DATABASE_URL`, `TEST_DATABASE_URL` and `SCHEDULING_TEST_DATABASE_URL` were set to it explicitly. It is migrated only up to `v3_intakev3`. Nothing touched the demo or QA databases.

### Failures outside this domain (not caused by intake changes)

- `tests/test_audit_booking.py::test_cutoff_and_retry[...]` (4 cases): `TypeError: 'refresher' is an invalid keyword argument for Booking`. This comes from another in-progress change to the scheduling model.
- `tests/test_scheduling.py::test_postgres_simultaneous_bookings...`, `tests/test_operations_postgres.py` (2 tests): they need the full migration chain, and the test database stops at `v3_intakev3`.
- `tests/test_routeplus.py::test_routeplus`: belongs to the routeplus work.

`tests/test_enquiries.py` run alone errors at teardown at HEAD too (it drops tables whose foreign keys point at models it has not imported). It passes in the full suite. The new tests import `app.main` to avoid this.

### Not verified

- No browser run of the UI. The shared browser was off limits and no isolated stack was started. The UI was only compiled, and the import parser unit-tested.
- Other agents also add `v3_*` migrations off `v2_assurance`, so the repository will have several heads. A final merge revision is needed, and `alembic check` could not be run for that reason.
