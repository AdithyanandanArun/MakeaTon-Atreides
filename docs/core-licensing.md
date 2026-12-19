# Core and licensing reading guide

Read the numbered sections in issue order. The first file in each section is the main entry point. With the exception of the deliberate integration tests, the runtime code uses recorded student, course, booking, document and assessment data.

## Issue 1 · Shared application foundation

| Files | What to read |
| --- | --- |
| `backend/app/main.py` | Follow app creation, the lifespan, middleware, router registration, and the liveness and database health checks. |
| `backend/app/core/config.py`, `.env.example`, `backend/.env.example` | Load configuration and apply environment precedence. |
| `backend/app/api/dependencies.py`, `backend/app/db/session.py`, `backend/app/db/base.py` | Connect request dependencies to an isolated SQLAlchemy session and define shared model metadata. |
| `backend/app/api/router.py`, `backend/app/api/contracts.py`, `backend/app/core/errors.py`, `backend/app/core/pagination.py` | Register routers and share response, failure and pagination contracts. |
| `compose.yaml`, `backend/alembic.ini`, `backend/migrations/env.py`, `backend/migrations/versions/0001_foundation.py` | Start PostgreSQL and apply the common migration baseline. |
| `frontend/index.html`, `frontend/src/main.jsx`, `frontend/src/app/App.jsx`, `frontend/src/app/routes.jsx` | Load React and configure its browser routes and shared navigation. |
| `frontend/src/api/client.js`, `frontend/src/api/types.js`, `frontend/vite.config.js` | Send requests, interpret API failures and bundle the web application. |
| `backend/tests/test_foundation.py`, `README.md` | Demonstrate pagination, validation, health checks and local startup. |

## Issue 2 · Accounts and authentication

| Files | What to read |
| --- | --- |
| `backend/app/modules/identity/router.py` | Follow signup, login, logout, account listing, account changes and password changes. |
| `backend/app/modules/identity/service.py`, `models.py`, `schemas.py`, `bootstrap.py` | Verify credentials, store and revoke sessions, validate data and create the first administrator. The latter three files are siblings of the service. |
| `backend/app/core/security.py`, `backend/app/api/dependencies.py` | Hash credentials and inject the current account and role checks into route handlers. |
| `backend/migrations/versions/0002_identity_create_accounts_and_login_sessions.py`, `backend/tests/test_identity.py` | Create the identity tables and test expiry, revoked access, and administrator permissions. |
| `frontend/src/features/auth/` | Read `SignInPage.jsx`, `StudentSignupPage.jsx`, `AccountPage.jsx`, and `AccountAdministrationPage.jsx` for the matching browser flows. |

## Issue 3 · Registration and enrolment

| Files | What changed |
| --- | --- |
| `backend/app/modules/students/router.py` | Added profile, application, trial conversion, staff search, course selection and review endpoints. |
| `backend/app/modules/students/models.py` | Added one profile per account and one registration per vehicle category. Added timestamped review history. |
| `backend/app/modules/students/schemas.py` | Defined phone, category and staff decision validation and the student journey response. |
| `backend/app/modules/students/service.py` | Added profile updates and registration state transitions. Transactions prevent duplicate submissions, and conversion keeps the existing profile. |
| `backend/app/integrations/operations.py` | Reads courses and verifies that a completed trial belongs to the same student and category. Driving tests reuse this file. |
| `backend/migrations/versions/0003_registration_store_student_registration_and_review_.py` | Creates profiles, registrations and event tables. |
| `frontend/src/features/students/EnrolmentPage.jsx` | Renders the profile form, trial or direct application, category selection and registration history. |
| `frontend/src/features/students/StudentRecordsPage.jsx` | Adds search, record selection, trial conversion, course assignment, approval and rejection. |

## Issue 4 · Documents

| Files | What changed |
| --- | --- |
| `backend/app/modules/documents/router.py` | Added owner-scoped checklist, uploads, file preview and download, review history and staff review. |
| `backend/app/modules/documents/models.py` | Stores each private file version and each review separately. |
| `backend/app/modules/documents/schemas.py` | Defines document metadata, expiry and rejection requirements. |
| `backend/app/modules/documents/service.py` | Finds current uploads and effective verification status. Reusable verified documents feed licence preparation. |
| `backend/app/integrations/document_storage.py` | Bounds file size and validates extension and content signature. |
| `backend/migrations/versions/0004_documents_store_private_document_versions_and_.py` | Adds upload and review tables. |
| `frontend/src/features/documents/StudentDocumentsPage.jsx`, `DocumentReviewPage.jsx` | Adds upload, preview, download and history, plus staff verification and rejection controls. |

## Issue 5 · Learner’s licence

| Files | What changed |
| --- | --- |
| `backend/app/modules/licensing/router.py` | Added application, appointment, result, issuance and practical eligibility endpoints. |
| `backend/app/modules/licensing/models.py` | Stores category-specific applications, evidence, attempts and verified licences. |
| `backend/app/modules/licensing/schemas.py` | Validates references, test results, appointment times and licence validity periods. |
| `backend/app/modules/licensing/service.py` | Prepares applications from verified records and enforces state transitions. The booking gate checks the approved category, validity dates and verified document. |
| `backend/migrations/versions/0005_licensing_track_licence_applications_and_test_.py` | Adds the licence workflow tables. |
| `frontend/src/features/licensing/LicenceApplicationsPage.jsx`, `RtoApplicationsPage.jsx` | Displays progress, references and appointments to students and exposes the workflow to staff. |

## Issue 6 · Driving test and licence issuance

| Files | What changed |
| --- | --- |
| `backend/app/modules/licensing/service.py` | Checks the learner’s licence, completed practical lessons and latest readiness approval. Links a matching test reservation to each attempt and keeps retest history. |
| `backend/app/modules/licensing/schemas.py` | Requires the attempt number for result updates so a stale request cannot update a newer retest. |
| `backend/app/integrations/operations.py` | Looks up lesson counts, readiness decisions, and vehicle and instructor reservations. |
| `frontend/src/features/licensing/RtoApplicationsPage.jsx` | Adds driving application preparation and the fleet reservation field. |
| `frontend/src/features/licensing/LicenceApplicationsPage.jsx` | Shows the assigned vehicle and instructor, outcome history and final licence. |

## Issue 7 · Manual RTO workflow

| Files | What changed |
| --- | --- |
| `backend/app/modules/licensing/router.py` | Shows reused profile information and missing proofs. Generates a private, downloadable preparation worksheet. |
| `backend/app/modules/licensing/service.py` | Stores the external reference through the provider while retaining application state in FirstGear. |
| `backend/app/integrations/rto/gateway.py`, `manual.py` | Defines the provider interface and implements manual reference recording. |
| `frontend/src/features/licensing/RtoApplicationsPage.jsx` | Shows applicant details, missing evidence and the worksheet link. |

## Issue 8 · Permissions and audit history

| Files | What changed |
| --- | --- |
| `backend/app/modules/audit/router.py` | Adds paginated audit search and administrator-only instructor account linking. |
| `backend/app/modules/audit/models.py`, `schemas.py` | Define event metadata, indexes, and the operational instructor mapping. |
| `backend/app/modules/audit/service.py` | Records changes inside business transactions and checks instructor allocations. |
| `backend/app/api/dependencies.py`, `backend/app/db/session.py` | Attach the authenticated actor to the session and record booking and payment ORM changes after a flush. |
| `backend/app/modules/students/router.py`, `students/service.py` | Scope student records to their owner, authorized staff and assigned instructors. |
| `backend/app/modules/documents/service.py`, `identity/router.py`, `identity/service.py`, `licensing/router.py`, `licensing/service.py` | Record uploads, verification, permissions and licence workflow changes in their own transactions. Paths after the first share `backend/app/modules/`. |
| `backend/migrations/versions/0006_audit_store_audit_history_and_instructor_.py` | Adds audit and instructor mapping tables. |
| `frontend/src/features/audit/AuditLogPage.jsx`, `frontend/src/features/auth/AccountAdministrationPage.jsx` | Provide audit search and an instructor linking form. |
| `backend/tests/test_student_workflow.py` | Runs registration through licence issuance, rejects private file access, and verifies that rolled-back bookings or payments leave no audit event. |

`backend/app/api/router.py`, `backend/migrations/env.py`, `frontend/src/app/routes.jsx`, and `frontend/src/features/auth/AccountPage.jsx` wire these files into the running application.

## Cross-team integration

The PostgreSQL integration tests exercise the expected operations and assessment table shapes with fixture records. The full teammate branches still need a coordinated merge because their account models, authentication, bootstrap migration and student identifiers differ. Use the core account UUID for authentication and the numeric student profile ID for course, reservation and assessment links. The [README](../README.md#core-licensing-workflows) gives the service contracts and the regular booking admission check.
