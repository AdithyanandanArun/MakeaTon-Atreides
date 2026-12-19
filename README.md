# FirstGear

FirstGear pairs FastAPI and PostgreSQL with a React, JavaScript and Tailwind web client. The [MVP addendum](FIRSTGEAR_MVP_ADDENDUM.md) describes the planned business workflows.

## Local setup

Use Python 3.12+, Node 22 and Docker Compose. Copy the example once for a fresh checkout. Keep the PostgreSQL settings and DATABASE_URL in sync. Backend settings load the root environment file, then backend/.env, then process variables in increasing precedence.

```sh
cp .env.example .env
# Generate a private signing key in the new local file.
python3 -c 'import secrets, pathlib; p=pathlib.Path(".env"); p.write_text(p.read_text().replace("JWT_SECRET_KEY=", "JWT_SECRET_KEY="+secrets.token_hex(32)))'
docker compose up -d --wait postgres
python3 -m venv .venv
source .venv/bin/activate
cd backend
python -m pip install -r requirements-dev.txt
alembic upgrade head
python -m app.modules.identity.api  # create the initial manager once
python -m pytest
python -m uvicorn app.main:app --reload
```

Open [Swagger UI](http://localhost:8000/docs) or [OpenAPI JSON](http://localhost:8000/openapi.json). GET /health checks the API process. GET /health/db runs SELECT 1 and returns 503 if PostgreSQL is unavailable.

In a second terminal from the repository root, start the web client.

```sh
cd frontend
npm ci
npm run build
npm run dev
```

Open the Vite URL and sign in. The development server proxies /api to port 8000. To change the API origin copy frontend/.env.example to frontend/.env and adjust VITE_API_BASE_URL. Allow the matching web origin in CORS_ORIGINS.

## Operations workflow

1. Create instructor logins in Accounts and use their IDs in Instructors. Set working days, hours in India time, categories and leave. Configure courses, routes and fleet vehicles.
2. Record an enquiry and convert it to a trial or enrolment. Conversions reuse the student ID for a matching normalized phone number. Use Accounts to activate a login for a converted student.
3. For practical lessons, a manager reviews eligibility on the dashboard. Record an invoice and cash or UPI payments in Billing. Full payment issues lesson credits. For combined courses select the category to credit on the invoice. No-shows consume a held credit. Cancellation releases it subject to expiry.
4. Use Scheduling to find slots and manage lessons. Instructors see their assigned calendar. The lesson record shows event history. Fleet test and maintenance blocks share PostgreSQL overlap protection with lessons.
5. Reports uses payment dates for revenue and invoice dates for receivables. Managers can record expenses and staff can export filtered totals.

The operations branch builds on the foundation at 461c427. Account and student records here provide the integration points pending the separate core licensing and learning implementations. Eligibility is a manual manager decision. Document and application counts use review flags. Test results come from student records. Scheduling events are stored in scheduling_events for downstream consumers. The API does not send messages to external providers.

Run the complete suite from backend with a dedicated empty PostgreSQL database ending in _test. Install btree_gist in that database first. Set TEST_DATABASE_URL and SCHEDULING_TEST_DATABASE_URL to its SQLAlchemy postgresql+psycopg URL, then run python -m pytest. PostgreSQL tests use isolated schemas. The application migration also needs permission to install btree_gist if absent.

## Shared feature contracts

Register feature routers in backend/app/api/router.py. Use the default /api/v1 prefix. Declare Pydantic response models so clients can inspect schemas in OpenAPI. Single resources return JSON objects directly, creates return 201 and empty successes return 204. Use snake_case fields, integer IDs for operations resources and ISO 8601 timestamps with UTC offsets.

Use Pagination through Depends() with one-based page and page_size (default 20, maximum 100). Apply permissions and filters before counting, order by a stable key with id as a tie-breaker, then apply offset and limit. Return Page[YourSchema] from app.api.contracts.

```json
{"items": [], "page": 1, "page_size": 20, "total": 0}
```

Raise HTTPException with a public message. Use 401 for missing credentials, 403 for forbidden actions, 404 for missing records, 409 for conflicts and 422 for invalid input. The validation response includes field details.

```json
{"error":{"code":"validation_error","message":"Check the submitted fields.","details":[{"field":"query.page","message":"Input should be greater than or equal to 1"}]}}
```

Initial shared vocabulary for feature owners to implement in their schemas:

| Field | Values |
| --- | --- |
| role | student, instructor, manager, technical_staff, administrator |
| vehicle_categories | Array containing two_wheeler, four_wheeler or both entries |
| registration_status | draft, submitted, under_review, approved, rejected, withdrawn |
| document_status | pending, verified, rejected, expired |
| application_status | draft, submitted, scheduled, passed, failed, issued |
| booking_status | confirmed, completed, cancelled, no_show |

Keep feature screens under frontend/src/features. Register operations screens and role navigation in app/App.jsx. Use Tailwind's slate surfaces, blue focus indicators, responsive widths, semantic headings and labelled controls. Call apiRequest with the full API path and optional token or FormData. Handle ApiError status, code and details alongside network errors and empty states.

## Migration coordination

The baseline 0001_foundation establishes an empty schema. Each owner imports their models into backend/migrations/env.py and creates a reviewed revision from the current head. Merge identity and student tables before dependent enrolment, scheduling and assessment foreign keys. Coordinate course references with the operations owner. Rebase unpublished revisions on the latest merged head. For already shared parallel heads, review dependencies and create an Alembic merge revision. Verify a single head, upgrade an empty database and run alembic check before merging.
