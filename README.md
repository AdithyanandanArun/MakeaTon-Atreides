# FirstGear

FirstGear is an all-in-one platform for running a driving school. It covers the whole learner journey: enquiry, admission, course choice, lesson booking, training, licence tests and fees. Owners, managers, office staff, instructors, parents and students each get their own workspace.

**Live demo:** [firstgear-a3cz.onrender.com](https://firstgear-a3cz.onrender.com). It runs on Render's free tier, so the first request after a quiet period can take up to a minute.
**Demo video:** [brag-output/firstgear-demo.mp4](brag-output/firstgear-demo.mp4)

[Additional requirements, verification and rollout limits](docs/qa/delivery/README.md)

## What it does

| Area | Highlights |
| --- | --- |
| Enquiries and admissions | Lead register with contact history, follow-ups and conversion into student accounts. WhatsApp messages become enquiries automatically. |
| Courses | Course catalogue with versions, packages per vehicle category and student course selection. |
| Scheduling | Availability search across instructors, vehicles and routes, preferred instructors and times, waitlists, recurring schedules and shared lessons. Row-level locking prevents two learners taking the last seat. |
| Auto-booking and AI calls | Opted-in learners get provisional lessons booked for them. A Bolna voice agent calls to confirm, and reschedules or callback requests go to staff. |
| Training | Attendance, lesson completion, skill assessments, mastery tracking, learning centre and exams. |
| Licensing | Registration, document verification, learner's and driving licence applications, RTO test slots and results. |
| Billing | Invoices, instalments, lesson credits, adjustments, refunds and online fee checkout through Razorpay. |
| Staff and finance | Staff accounts and roles, attendance, payroll, expenses, reports and an audit history. |
| Notifications | In-app notifications, plus WhatsApp for learners who opted in. A background worker handles reminders and retries. |

## Architecture

```
React (Vite, Tailwind)  ──►  FastAPI (/api/v1)  ──►  PostgreSQL 16
                                │
                                ├── notification worker (reminders, WhatsApp, AI calls, checkout reconciliation)
                                └── integrations: Meta WhatsApp Cloud API · Bolna voice AI · Razorpay
```

- `backend/app/modules/*`: one package per domain (scheduling, billing, licensing, automation, enquiries and others), each with models, schemas, a service and an API router.
- `backend/migrations`: Alembic migration chain with a single head.
- `frontend/src/features` and `frontend/src/app`: React screens behind a shared, role-aware layout.
- Errors share one envelope, `{"error": {"code", "message"}}`. The web client shows the server's message for expected 4xx errors and a generic message with a support reference for server errors.

Start with the [operations guide](docs/V2-operations.md) for Docker, HTTPS and backup instructions. See [HTTP security](docs/V2-http-security.md), the [product specification](SPEC.md), [verification notes](GATES.md) and the [50-case QA register](docs/qa/README.md) before deploying.

## Local development with demo records

Use an isolated PostgreSQL volume. For a second checkout, choose a distinct Compose project name and unused V2 ports. Keep the database URL in sync. The demo refuses to modify an existing account database.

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

## Try the V2 demo

The demo command asks for one local password of 15 to 128 characters. It creates fictional records and 15 accounts, prints their operational IDs and refuses to overwrite accounts. Use [Sign in](http://localhost:5173/sign-in). Sign out from **Account** when changing roles or use separate browser profiles. Sessions expire after 30 minutes by default.

| Account | What to try |
| --- | --- |
| `student@example.com` | Open **My progress**. A fresh demo starts at practical training with an approved registration, verified learner’s licence and 20 paid lesson credits, including two reservations. Complete the assigned lesson in **Learning**. |
| `coach@example.com` | Open **Instructor dashboard** to see the student and timetable. Use **Operations → Scheduling** for attendance and completion. |
| `admin@example.com` | Open **Account → Student records** to review documents and licence applications. **Operations** contains courses, routes, instructors, fleet, billing and reports. |
| `parent@example.com` | Check the linked learner, timetable and paid invoice in My family. |
| `manager@example.com` | Review school activity, supplier settings, reports and payroll. |
| `staff@example.com` | Handle callbacks, admissions, courses and fleet records. |

The additional instructors use `coach2@example.com` through `coach10@example.com`. Run `python -m app.modules.notifications.worker` from the same backend environment for background reminders.

### Test a practical lesson

1. As the student, choose **Operations → Scheduling → Book a lesson**. Select **Practical lesson**, **Four-wheeler**, a date two or three days ahead, an eligible instructor and the available route and stops.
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
  export DATABASE_URL="postgresql+psycopg://firstgear:firstgear_local@127.0.0.1:55438/firstgear_test"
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

## Integrations

Every integration is off until you configure it. Set secrets in Render's **Environment** settings or in your local `.env` file, and never commit them.

### WhatsApp (Meta Cloud API)

Inbound messages become enquiries, and each new enquiry gets one welcome reply with a link to the website. Learners who opted in receive notifications on WhatsApp, and staff can reply from the enquiry's history. Replying `STOP` withdraws consent. Setup: [docs/whatsapp.md](docs/whatsapp.md).

Variables: `WHATSAPP_ENABLED`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_APP_SECRET`, `WHATSAPP_VERIFY_TOKEN`, and optionally `WHATSAPP_TEMPLATE_NAME` and `WHATSAPP_TEMPLATE_LANGUAGE`.

### AI confirmation calls (Bolna)

When auto-booking creates a provisional lesson for a learner who consented to calls, the worker asks Bolna to place the call. It then polls the execution result. Only a high-confidence confirmation confirms the lesson. Reschedule requests and unclear outcomes go to staff under **Needs follow-up**. Setup and behaviour: [docs/qa/delivery/calladapter.md](docs/qa/delivery/calladapter.md).

Variables: `AUTOMATION_CALLS_ENABLED=true`, `AUTOMATION_CALL_PROVIDER=bolna`, `BOLNA_API_KEY`, `BOLNA_AGENT_ID`, `BOLNA_FROM_PHONE_NUMBER`. Set `BOLNA_TEST_RECIPIENT` to restrict calls to a single pilot number.

### Fee checkout (Razorpay)

Students open **Pay fees**, choose an invoice and pay the full balance or an instalment by UPI or card. A captured payment is recorded once, through the signed webhook, the confirmation call or the worker's reconciliation, whichever arrives first. While an online payment is open, staff can't record desk payments, adjust the invoice or refund it, which prevents double collection. Details and known limits: [docs/qa/delivery/checkout.md](docs/qa/delivery/checkout.md).

| `CHECKOUT_PROVIDER` | Behaviour |
| --- | --- |
| `manual` (default) | Students are told to pay at the school desk. |
| `sandbox` | Simulated payments, only when `APP_ENV=development`. |
| `razorpay` | Hosted checkout. Requires test keys (`rzp_test_…`): `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`. Subscribe Razorpay's `payment.captured` event to `/api/v1/billing/checkout/webhooks/razorpay`. |

## Deployment

**Hosting:** Render free tier, defined in [render.yaml](render.yaml). It runs a Docker web service in Singapore with an embedded notification worker and a managed PostgreSQL 16 database.

**Pipeline:** every push to `main` or `test` runs [.github/workflows/deploy.yml](.github/workflows/deploy.yml). The workflow verifies migrations, runs the backend tests, builds the Render image, smoke-tests the packaged app, and exercises all six roles against a seeded, disposable app in a browser. Render deploys **only from `main`** and only after these checks pass (`autoDeployTrigger: checksPass`). To release work from `test`, fast-forward `main` to it.

For self-hosting, follow the [Compose deployment guide](docs/V2-operations.md) to run the worker and persist uploads alongside PostgreSQL. Turn on provider integrations only after you have their credentials and approvals.

## Future implementation

**Payments**
- Gateway refunds through Razorpay, with idempotent initiation, status reconciliation and matching accounting reversals. Today, refunds only update the ledger.
- Automatic resolution of checkout orders that time out at creation, plus a staff screen to review and cancel open orders.
- Live Razorpay keys after a security review, a content security policy for the checkout script, and receipts sent by email and WhatsApp.
- Payment links and automatic reminders for overdue instalments.

**AI calls and messaging**
- Move Bolna from the single-number pilot to all consenting learners, with call scheduling windows and per-learner language choice.
- Let the voice agent offer and book specific alternative slots instead of handing reschedules to staff.
- WhatsApp self-service: course and price questions answered from the live catalogue, lesson booking and rescheduling over chat, and approved message templates for every notification.
- Missed-lesson and payment reminder calls.

**Learners and instructors**
- Native mobile apps with push notifications, building on the existing installable web app.
- Live lesson tracking and route playback for instructors and parents.
- Smarter instructor matching that weighs ratings, learner progress and travel time.
- Mock test practice with progress analytics before the RTO test.

**School operations**
- Multi-branch support, with separate schedules, fleets and reports per branch.
- Fleet maintenance prediction from mileage and incident history.
- Integration with government licensing services where official APIs exist, replacing today's manual RTO references.
- An owner analytics dashboard covering revenue, conversion funnels, instructor utilisation and pass rates.

**Platform**
- Paid hosting tier so the app doesn't sleep, a separate worker service and automated database backups.
- Error monitoring and tracing, and code-splitting to shrink the main frontend bundle.
- Frontend unit tests alongside the existing browser role checks.
