# FirstGear

FirstGear pairs FastAPI and PostgreSQL with a React, JavaScript and Tailwind web client. The [MVP addendum](FIRSTGEAR_MVP_ADDENDUM.md) describes the planned business workflows.

## Local setup

Use Python 3.12+, Node 22 and Docker Compose. Copy the example once for a fresh checkout. Keep the PostgreSQL settings and DATABASE_URL in sync. Backend settings load the root environment file, then backend/.env, then process variables in increasing precedence.

```sh
cp .env.example .env
docker compose up -d --wait postgres
python3 -m venv .venv
source .venv/bin/activate
cd backend
python -m pip install -r requirements-dev.txt
alembic upgrade head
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

Open [Project status](http://localhost:5173/project) to check the connection. To change the API origin copy frontend/.env.example to frontend/.env and adjust VITE_API_BASE_URL. Allow the matching web origin in CORS_ORIGINS.

## Shared feature contracts

Register feature routers in backend/app/api/router.py. Use the default /api/v1 prefix. Declare Pydantic response models so clients can inspect schemas in OpenAPI. Single resources return JSON objects directly, creates return 201 and empty successes return 204. Use snake_case fields, UUID strings for resource IDs and ISO 8601 timestamps with UTC offsets.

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

Keep feature screens under frontend/src/features. Register screens within the shared layout in app/routes.jsx. Use Tailwind's slate surfaces, blue focus indicators, responsive widths, semantic headings and labelled controls. Call apiRequest with the full API path and optional token or FormData. Handle ApiError status, code and details alongside network errors and empty states.

## Migration coordination

The baseline 0001_foundation establishes an empty schema. Each owner imports their models into backend/migrations/env.py and creates a reviewed revision from the current head. Merge identity and student tables before dependent enrolment, scheduling and assessment foreign keys. Coordinate course references with the operations owner. Rebase unpublished revisions on the latest merged head. For already shared parallel heads, review dependencies and create an Alembic merge revision. Verify a single head, upgrade an empty database and run alembic check before merging.

## Local sign-in and staff accounts

After applying migrations, run `python -m app.modules.identity.bootstrap` from `backend` to create an administrator. The prompt accepts the initial password without echoing it. Open `/account` in the frontend to sign in. Administrators can create, activate, deactivate and change the roles of accounts under `/accounts`. Students can sign up directly and change their password from `/account`.

Use the same hostname for the frontend and API, such as `localhost` for both. The browser sends an HTTP-only session cookie. Set `SESSION_COOKIE_SECURE=true` for HTTPS deployments. Sessions expire after `SESSION_EXPIRE_MINUTES` and are revoked on sign-out or changes to the account password, role or activation status. Feature routers can inject `CurrentUser` and apply `require_roles(...)` from `app.api.dependencies`.

To run the identity integration tests, point `DATABASE_URL` at a disposable PostgreSQL database, apply migrations and run `FIRSTGEAR_TEST_POSTGRES=1 python -m pytest`.

## Core licensing workflows

The [core and licensing reading guide](docs/core-licensing.md) lists the files in issue order.

From the Account page, a student can create their registration profile, upload proof and track both types of licence application. Administrators, managers and technical staff can search student records and access document and application review. Administrators can link sign-in accounts to operations instructor profiles. Administrators and managers can view audit history.

The application worksheet is a staff preparation record for off-platform submission. Staff record the external reference, appointment, result and verified licence after receiving them. Operations staff reserve a test vehicle and instructor first. The driving application then links that reservation and stores the assigned IDs with the test attempt.

The core licensing branch uses UUIDs for sign-in accounts and numeric IDs for operational student profiles. Scheduling should pass the student profile ID and vehicle category to `practical_eligibility()` for regular bookings and recheck permission at confirmation. Course assignments, completed trials and test reservations read the operations tables. Driving eligibility also consumes the latest assessment readiness decision for the same student and category. Merge the provider migrations and reconcile the account and student schemas before deploying the combined product. Validation fails closed when required provider records are unavailable.

Booking and payment changes made through the shared SQLAlchemy session create audit events with the authenticated actor. Mutations that use direct SQL or a separate session can call `record_change()` in the same transaction. Audit entries contain event metadata rather than files, credentials or payment details.
