# FirstGear

FirstGear pairs FastAPI and PostgreSQL with a React, JavaScript and Tailwind web client. The integrated MVP connects registration and licensing (#31), scheduling and operations (#29), and learning and assessment (#30) through one browser session and PostgreSQL database. See the [MVP requirements](FIRSTGEAR_MVP_ADDENDUM.md).

## Local setup

Use a **fresh PostgreSQL database** for this combined schema. Standalone operations and learning branches had separate migration histories. Keep those databases intact and use a different Compose project and free port for this checkout. For example, set `COMPOSE_PROJECT_NAME=firstgear-mvp` and `POSTGRES_PORT=55441` in the root `.env` and change the port in `DATABASE_URL` to match.

Use Python 3.12+, Node 22 and Docker Compose. Copy the example once for a fresh checkout. Keep the PostgreSQL settings and DATABASE_URL in sync. Backend settings load the root environment file, then backend/.env, then process variables in increasing precedence.

```sh
cp .env.example .env
docker compose up -d --wait postgres
python3 -m venv .venv
source .venv/bin/activate
cd backend
python -m pip install -r requirements-dev.txt
alembic upgrade head
alembic check
python -m app.demo  # optional, once on an empty local development database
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

## Try the integrated MVP

The demo command asks for one local password of 15 to 128 characters. It creates fictional documents and three accounts, prints their operational IDs and refuses to overwrite accounts. Use [Sign in](http://localhost:5173/sign-in). Sign out from **Account** when changing roles or use separate browser profiles. Sessions expire after 30 minutes by default.

| Account | What to try |
| --- | --- |
| `student@example.com` | Open **My progress**. A fresh demo starts at practical training with an approved registration, verified learner’s licence and five paid lesson credits. Complete the assigned lesson in **Learning**. |
| `coach@example.com` | Open **Instructor dashboard** to see the student and timetable. Use **Operations → Scheduling** for attendance and completion. |
| `admin@example.com` | Open **Account → Student records** to review documents and licence applications. **Operations** contains courses, routes, instructors, fleet, billing and reports. |

### Test a practical lesson

1. As the student, choose **Operations → Scheduling → Book a lesson**. Select **Practical lesson**, **Four-wheeler**, a date two or three days ahead, **Demo Coach**, **City Loop**, **North Gate** and **South Gate**.
2. Choose **Find available times**, select a slot and choose **Confirm booking**. Check the booking date on the calendar, the notification, the next lesson and the drop in available credits. Cancelling outside the notice window releases the reservation.
3. As the coach, open the same calendar date. Select **Mark attended**, then **Complete lesson**. Choose **Record assessment** on the completed booking. Enter objectives and feedback, rate the skills and save. Confirm that the student dashboard shows a completed lesson, used credit, feedback and updated mastery. Readiness is a separate instructor decision.
4. To exercise the eligibility block, sign up a different student, save a phone number and submit a direct registration from **Account**. Regular training requires an approved registration and a valid, verified learner’s licence. Trials follow their own allowance. Use fictional documents only.
5. For a driving test, complete the course’s required lessons and record a ready-for-test decision. Staff prepare the application, record an external reference, reserve a driving test slot with a vehicle and instructor, link the booking ID, record the result and verify the issued licence. A failed test allows another attempt. All RTO submission and reference tracking is manual. No live government service is called.

### Automated checks

Use a separate disposable database for the full suite. From the repository root with the virtual environment active, these commands assume the default local Compose credentials. Create the test database once. Use a new test database name ending in `_test` if the name is already taken.

```sh
docker compose exec -T postgres createdb -U firstgear firstgear_test
(
  cd backend
  export DATABASE_URL="postgresql+psycopg://firstgear:firstgear_local@127.0.0.1:5432/firstgear_test"
  export FIRSTGEAR_TEST_POSTGRES=1 TEST_DATABASE_URL="$DATABASE_URL" SCHEDULING_TEST_DATABASE_URL="$DATABASE_URL"
  alembic upgrade head && alembic check && python -m pytest -q
)
npm --prefix frontend run build
```

Use your actual PostgreSQL port in the test URL. The PostgreSQL tests cover booking collisions, credits, access restrictions, document reviews, retests and licence issuance. The in-memory tests cover learning, dashboards and notifications.

## Shared feature contracts

Register feature routers in backend/app/api/router.py. Use the default /api/v1 prefix. Declare Pydantic response models so clients can inspect schemas in OpenAPI. Single resources return JSON objects directly, creates return 201 and empty successes return 204. Use snake_case fields, UUIDs for login accounts and numeric operational IDs for students and instructors and ISO 8601 timestamps with UTC offsets.

Use Pagination through Depends() with one-based page and page_size (default 20, maximum 100). Apply permissions and filters before counting, order by a stable key with id as a tie-breaker, then apply offset and limit. Return Page[YourSchema] from app.api.contracts.

```json
{"items": [], "page": 1, "page_size": 20, "total": 0}
```

Raise HTTPException with a public message. Use 401 for missing credentials, 403 for forbidden actions, 404 for missing records, 409 for conflicts and 422 for invalid input. The validation response includes field details.

```json
{"error":{"code":"validation_error","message":"Check the submitted fields.","details":[{"field":"query.page","message":"Input should be greater than or equal to 1"}]}}
```

Shared API vocabulary

| Field | Values |
| --- | --- |
| role | student, instructor, manager, technical_staff, administrator |
| vehicle_categories | Array containing two_wheeler, four_wheeler or both entries |
| registration_status | trial_requested, submitted, approved, rejected |
| document_status | pending, verified, rejected, expired |
| application_status | prepared, submitted, scheduled, passed, failed, issued |
| booking_status | confirmed, attended, completed, cancelled, no_show |

Keep feature screens under frontend/src/features. Register screens within the shared layout in app/routes.jsx. Use Tailwind's slate surfaces, blue focus indicators, responsive widths, semantic headings and labelled controls. Call apiRequest with the full API path and a JSON body or FormData when needed. The client sends the session cookie. Handle ApiError status, code and details alongside network errors and empty states.

## Migration coordination

The combined migration chain starts at `0001_foundation`, adds core tables through `0006_audit`, then applies operations, logbook and learning migrations. Use `alembic heads` to verify a single head. Register new models in `backend/migrations/env.py`, review the next migration and run `alembic check` on a migrated test database.

## Local sign-in and staff accounts

For a clean school without demo accounts, apply migrations and run `python -m app.modules.identity.bootstrap` from `backend` to create an administrator. The prompt accepts the initial password without echoing it. Open `/account` in the frontend to sign in. Administrators can create, activate, deactivate and change the roles of accounts under `/accounts`. Students can sign up directly and change their password from `/account`.

Use the same hostname for the frontend and API, such as `localhost` for both. The browser sends an HTTP-only session cookie. Set `SESSION_COOKIE_SECURE=true` for HTTPS deployments. Sessions expire after `SESSION_EXPIRE_MINUTES` and are revoked on sign-out or changes to the account password, role or activation status. Feature routers can inject `CurrentUser` and apply `require_roles(...)` from `app.api.dependencies`.

To run the identity integration tests, point `DATABASE_URL` at a disposable PostgreSQL database, apply migrations and run `FIRSTGEAR_TEST_POSTGRES=1 python -m pytest`.

## Core licensing workflows

The [core and licensing reading guide](docs/core-licensing.md) lists the files in issue order.

From the Account page, a student can create their registration profile, upload proof and track both types of licence application. Administrators, managers and technical staff can search student records and access document and application review. Administrators can link sign-in accounts to operations instructor profiles. Administrators and managers can view audit history.

The application worksheet is a staff preparation record for off-platform submission. Staff record the external reference, appointment, result and verified licence after receiving them. Operations staff reserve a test vehicle and instructor first. The driving application then links that reservation and stores the assigned IDs with the test attempt.

An account UUID identifies the sign-in. Its numeric `operations_id` identifies the same person in scheduling, course assignments, learning, assessments and dashboards. Staff can link an unclaimed converted enquiry when creating a student account. Course approval also adds a learning enrolment. The scheduler checks practical eligibility at availability and confirmation. The dashboard reads local records directly through `backend/app/modules/dashboard/live.py`.

Booking and payment changes made through the shared SQLAlchemy session create audit events with the authenticated actor. Mutations that use direct SQL or a separate session can call `record_change()` in the same transaction. Audit entries contain event metadata rather than files, credentials or payment details.

## Render demo deployment

Connect this GitHub repository to Render and create a **Blueprint** from
`main` using the root `render.yaml`. It provisions one Free Docker web
service and one Free PostgreSQL database in Singapore. Render uses
**After CI Checks Pass** to deploy eligible commits on `main`. The GitHub
Actions workflow runs the PostgreSQL test suite and builds the deployment image.

The container builds and serves React alongside FastAPI on one origin, so
requests and session cookies use the same HTTPS host. It runs Alembic before
starting Uvicorn and Render uses `/health/db` as its health check.

For a fresh deployment, set `FIRSTGEAR_ADMIN_EMAIL` and
`FIRSTGEAR_ADMIN_PASSWORD` as secret service environment variables in Render.
The password must be 15–128 characters. Startup creates an administrator if
there is none. Remove both variables after signing in successfully. Keep the
credentials out of Git and GitHub Actions.

Use fictional data for this demo. Free web instances can sleep, their local
upload files disappear on restarts, and Free Render PostgreSQL expires after
30 days. Hosting real document uploads requires durable file storage.
