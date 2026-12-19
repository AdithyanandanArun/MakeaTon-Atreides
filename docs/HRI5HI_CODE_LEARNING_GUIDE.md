# FirstGear Learning & Progress — Code Learning Guide

This guide explains **all the important features you built** on `feature/learning-progress` (Issues **#21–#27**) in plain English, and tells you **exactly which files, functions, and line numbers to open** so you can understand every part and explain it confidently in demos, code reviews, or interviews.

---

## 1. How the Project Fits Together (Big Picture)

Every backend feature follows the same clean **4-layer pattern**, and every frontend feature follows a matching **3-layer pattern**:

```text
React Page (.jsx)  ──▶  Feature API helper (*Api.js)  ──▶  shared fetch (frontend/src/api/client.js)
                                                                       │ HTTP + Bearer JWT
                                                                       ▼
FastAPI Router (router.py)  ──▶  Pydantic Validation (schemas.py)  ──▶  Business Logic (service.py)  ──▶  SQLAlchemy ORM (models.py)  ──▶  PostgreSQL (migrations/)
```

- **Why this structure matters**:
  - `router.py` only handles HTTP paths, status codes, and who is allowed to call the endpoint.
  - `schemas.py` validates incoming JSON and controls *exactly* what fields leave the server (crucial for hiding exam answers!).
  - `service.py` holds all business rules (deduplication, grading, mastery math, rollback safety).
  - `models.py` + `migrations/versions/0002..0006` define tables, unique constraints, and `CHECK` constraints so the database itself protects data integrity.

---

## 2. Authentication & Role-Based Access Control (RBAC)

### What it does
Every protected API endpoint requires a signed **Bearer JWT token** (`Authorization: Bearer <token>`) and checks both **role** (`student`, `instructor`, `manager`, `technical_staff`, `admin`) and **ownership** (a student can never read or modify another student's data).

### Specific code to read
- **`backend/app/core/security.py`**
  - `UserRole` (`L27`) & `AuthenticatedUser` (`L53`): canonical roles and the decoded user object passed into endpoints.
  - `decode_access_token` (`L115`): verifies JWT signature, expiration (`exp`), subject (`sub`), and role; returns HTTP `401` if invalid.
  - `require_roles` (`L172`): dependency factory — e.g. `Depends(require_roles(UserRole.INSTRUCTOR, UserRole.MANAGER))` automatically returns HTTP `403` for unauthorized roles.
  - `assert_student_self_or_staff` (`L187`): lets staff view a student, lets a student view *only* their own ID, and blocks Student B from reading Student A (`403`).
- **`frontend/src/context/AuthContext.jsx`**
  - `decodeJwtPayload` (`L7`) & `AuthProvider` (`L29`): keeps the session token in `sessionStorage` and shares `{ token, user, setToken, clearToken }` across all React pages via `useAuth()` (`L59`).
- **`frontend/src/app/routes.jsx`**
  - `SessionTokenBar` (`L17`): header widget letting you paste/switch JWT tokens during testing until the Sign-In page (Issue #2) merges.

---

## 3. Learning Centre, Private PDFs & Deduplicated Assignments (Issue #21)

### What it does
Authorized staff (`instructor`, `manager`, `technical_staff`, `admin`) can create 5 types of learning materials (**YouTube videos**, **PDFs**, **theory lessons**, **traffic rules**, **road signs**) and assign them either to an individual student or to an entire course.

**Key engineering highlight — Zero Duplicate Tracking**:
If a resource is assigned to Course A, Course B, *and* directly to Student 1, the student only sees that resource **once** in their Learning Centre (with all assignment sources merged and the earliest due date shown), and completion is stored in **one** row per `(student_id, resource_id)`.

### Specific code to read
- **Database integrity — `backend/app/modules/learning/models.py`**
  - `LearningResource` (`L33`): stores all 5 resource types + `CHECK` constraints on `resource_type` and `vehicle_category`.
  - `LearningResourceAssignment` (`L119`): notice the `UniqueConstraint`s on `(resource_id, student_id)` and `(resource_id, course_id)` plus the `CheckConstraint` guaranteeing an assignment targets *either* a student *or* a course (never both or neither).
  - `LearningResourceCompletion` (`L159`): `UniqueConstraint("student_id", "resource_id")` guarantees completion can never be duplicated.
- **Business logic — `backend/app/modules/learning/service.py`**
  - `extract_youtube_video_id` (`L53`): safely parses `youtube.com/watch`, `youtu.be/`, `/embed/`, and `/shorts/` URLs and rejects invalid links.
  - `attach_resource_pdf` (`L268`) & `get_resource_pdf_file` (`L315`): security checks! Verifies `.pdf` extension, MIME type, **`%PDF-` magic header bytes**, 15 MB size cap, saves under a random UUID filename (never trusting user filenames), and streams only to authenticated users.
  - `_resolve_deduplicated_student_items` (`L485`): **read this function carefully!** It queries both direct student assignments and active course enrolments, groups them by `resource_id`, merges `assignment_sources`, picks the earliest `due_at`, and attaches the single completion record.
  - `upsert_completion` (`L671`): blocks students from marking unassigned resources (`403`) and auto-syncs `status` ↔ `progress_percent` (`completed` => `100%` + `completed_at`).
- **Frontend — `frontend/src/features/learning/`**
  - `ResourceAdminPage.jsx` (`L32`): staff form adapting fields dynamically by `resource_type`, plus assignment & enrolment forms.
  - `LearningCentrePage.jsx` (`L11`): student view with privacy-enhanced YouTube embed (`youtube-nocookie.com`), authenticated blob PDF download, and completion buttons.
- **Tests to study**: `backend/tests/test_learning_centre.py` — especially `test_overlapping_assignments_deduplicated_and_single_completion_tracked`.

---

## 4. Question Bank, Anti-Leak Timed Exams & Weak Topics (Issue #22)

### What it does
Staff author MCQ & road-sign questions and assemble them into timed **Road-Sign Quizzes**, **Practice Exams**, and **Learner's Licence Mock Tests**. Students take timed attempts, the server grades them, reveals explanations *only after submission*, retains every attempt, and computes **weak topics** (`< 70%` accuracy) + **`ll_theory_ready`**.

**Key engineering highlight — Anti-Cheat / Zero Answer Leakage**:
Never trust the browser to grade exams! Students get `403` on the raw question bank, and when starting an exam they receive `ExamQuestionPrompt` (which omits `correct_option_index` and `explanation`). Only after calling `/submit` does the server grade and return `AttemptResultRead` with explanations.

### Specific code to read
- **Models — `backend/app/modules/learning/models.py`**
  - `LearningQuestion` (`L195`), `LearningExam` (`L237`), `LearningExamQuestion` (`L284`), `LearningExamAttempt` (`L309`), `LearningExamAnswer` (`L345`). Notice `LearningExamAnswer.topic` snapshots the question's topic at grading time so topic analytics stay historically accurate.
- **Grading & Analytics — `backend/app/modules/learning/exam_service.py`**
  - `_build_attempt_start` (`L280`) & `start_exam_attempt` (`L310`): computes `expires_at = started_at + time_limit_minutes` and strips answer keys/explanations.
  - `submit_exam_attempt` (`L404`): **core grading logic** — checks ownership, blocks double-submit (`409`), compares `now > expires_at` to detect `timed_out`, grades every question on the server, calculates `score_pct` and `passed`, and builds the full explanation review.
  - `_compute_topic_performance` (`L337`) & `get_student_theory_progress` (`L568`): groups all graded answers by topic, flags `is_weak = accuracy < 70%`, and computes `ll_theory_ready` for licensing and dashboards.
- **Frontend — `frontend/src/features/learning/AssessmentPage.jsx`**
  - `formatSeconds` (`L24`) & the `useEffect` countdown timer inside `AssessmentPage` (`L31`): ticks every second against server `expires_at` and automatically calls `handleSubmitAttempt()` when time hits `00:00`.
- **Tests to study**: `backend/tests/test_learning_exams.py` — checks that `"correct_option_index" not in prompt`, `"explanation" not in prompt`, `409` on double submit, and `timed_out` detection.

---

## 5. Practical Skill Rubrics, Cross-Instructor Handover & Separate Readiness (Issue #23)

### What it does
Defines weighted **Two-Wheeler (5 skills)** and **Four-Wheeler (6 skills)** rubrics, lets instructors rate completed lessons (1–5 per skill), record objectives, weaknesses, feedback, and next-lesson focus, and tracks **Driving-Test Readiness** *separately* from raw skill mastery.

**Key engineering highlight — Mastery ≠ Readiness**:
A student can score 5/5 (100% mastery) on rated skills and still *not* be approved for the RTO driving test until an instructor or manager records an explicit `DrivingReadinessRecord` (`ready_for_test`) with rationale. This matches the MVP requirement to keep practical skills and driving readiness as separate, connected indicators.

### Specific code to read
- **Models — `backend/app/modules/assessments/models.py`**
  - `SkillRubricItem` (`L33`), `LessonAssessment` (`L58`), `LessonSkillRating` (`L108`), `DrivingReadinessRecord` (`L133`).
  - Look at `LessonAssessment.__table_args__`: `CheckConstraint("lesson_status = 'completed'")` and `UniqueConstraint("lesson_id", "student_id")` guarantee assessments can only be recorded once per completed lesson!
- **Service — `backend/app/modules/assessments/service.py`**
  - `DEFAULT_RUBRICS` (top of file) & `ensure_default_rubrics` (`L141`): idempotently seeds standard 2W and 4W skills.
  - `create_lesson_assessment` (`L223`): validates that every rated rubric item matches the lesson's `vehicle_category` (blocks mixing 2W skills into a 4W assessment with `422`).
  - `get_student_mastery` (`L322`): computes weighted mastery %, `improving` / `steady` / `declining` trend by comparing the last two scores per skill, weak skills, and `Counter`-ranked `recurring_weaknesses`.
  - `record_readiness_decision` (`L423`) & `get_student_readiness` (`L455`): stores explicit readiness decisions with a `mastery_snapshot_pct` while keeping `readiness_status` independent of mastery.
- **Frontend — `frontend/src/features/assessments/LessonAssessmentPage.jsx`** (`L23`)
  - Reads `?student_id=...&lesson_id=...&vehicle_category=...` via `useSearchParams()` so the Instructor Timetable links straight into a pre-filled assessment screen.
- **Tests to study**: `backend/tests/test_practical_assessments.py` — demonstrates Instructor A -> Instructor B handover and proves 100% mastery stays `not_ready` until explicitly approved.

---

## 6. Rollback-Safe Notifications & Replaceable External Adapters (Issue #26)

### What it does
Provides an in-app Notification Centre for all 8 driving-school events (`registration`, `document_review`, `resource_assignment`, `lesson_booking`, `lesson_cancellation`, `instructor_reassignment`, `test_appointment`, `payment_reminder`), prevents duplicate reminders via `dedupe_key`, never fires alerts if a database transaction rolls back, and keeps **Email, SMS, and WhatsApp** optional behind pluggable adapters.

**Key engineering highlight — Transactional Outbox / Post-Commit Hook Pattern**:
A common junior bug is calling an SMS/Email API *before* `db.commit()`. If the database commit fails or rolls back, the student receives a fake "Booking Confirmed!" SMS for a booking that doesn't exist. Here, we attach SQLAlchemy `after_commit` and `after_rollback` listeners so external adapters **only fire after a real commit**, and are **silently discarded on rollback**.

### Specific code to read
- **Adapter Pattern — `backend/app/integrations/notifications.py`**
  - `NotificationChannelAdapter` (`L35`): Python `Protocol` (interface) that any Email/SMS/WhatsApp provider implements.
  - `NoOpChannelAdapter` (`L45`): default zero-dependency adapter (`status="skipped"`).
  - `NotificationAdapterRegistry` (`L62`): lets you swap in a real provider (e.g. Twilio/SES) with one `adapter_registry.register(...)` call without changing any business code.
- **Rollback Safety & Deduplication — `backend/app/modules/notifications/service.py`**
  - `_attach_session_hooks` (`L36`): **must-read pattern!** Listens to SQLAlchemy `"after_commit"` (dispatches queued external channels and logs `NotificationDelivery`) and `"after_rollback"` (clears the pending queue).
  - `stage_notification` (`L85`): checks `dedupe_key` first (returning `deduplicated=True` if already sent), inserts the in-app `Notification` inside the caller's open transaction, and queues optional external channels in `db.info`.
  - `mark_notification_read` (`L233`) & `mark_all_read` (`L257`): enforces recipient ownership (`403` for other users).
- **Frontend — `frontend/src/features/notifications/NotificationCentrePage.jsx`** (`L26`) & **`frontend/src/app/routes.jsx`** (`L79`, `Layout` unread badge counter).
- **Tests to study**: `backend/tests/test_notifications.py` — `test_rollback_prevents_in_app_and_external_notifications_and_adapters_replaceable` proves **0 DB rows and 0 SMS calls** happen when `session.rollback()` runs!

---

## 7. Six-Stage Journey Tracker, Charts & Progress Reports (Issue #27)

### What it does
Computes a reusable **6-stage lifecycle tracker** (`Registration` → `Documents` → `Learner's Licence` → `Practical Training` → `Driving Test Application` → `Licence Issuance`), handles **brand-new enrolments**, **missing external data**, and **repeat attempts** (failed LL or driving test), and builds printable **Student Progress Reports** with skill & theory charts.

### Specific code to read
- **Cross-Module Read Model — `backend/app/modules/dashboard/models.py`**
  - `StudentLifecycleSnapshot` (`L16`): decoupled bridge table where licensing/operations/billing sync registration, documents, LL/DT attempts, next booking, and credits — so this branch works standalone now and integrates cleanly later.
- **Six-Stage State Machine — `backend/app/modules/dashboard/service.py`**
  - `build_journey_progress` (`L73`): walks through Stages 1–6 in order, assigns `completed` / `current` / `attention_needed` / `upcoming`, detects repeat attempts (`ll_attempts > 1` or `failed`), collects `pending_actions`, and safely defaults when `snapshot is None`.
  - `build_student_progress_report` (`L329`): combines learning completion (#21), theory attempts (#22), practical mastery & readiness (#23), and journey stages (#27) into chart-ready series + `data_completeness_notes` for brand-new students.
- **Reusable Frontend Visuals — `frontend/src/features/dashboard/`**
  - `JourneyProgress.jsx` (`L30`): reusable React component supporting both full mode (Student Dashboard & Report) and `compact` mode (Instructor Handover panel).
  - `ProgressCharts.jsx`: `SkillMasteryChart` (`L3`) and `TheoryScoreChart` (`L48` — pure responsive SVG `<polyline>` + `<circle>` chart with a dashed 60% pass line, zero heavy charting library needed!).
  - `StudentProgressReportPage.jsx` (`L9`): printable report using `window.print()`.

---

## 8. Unified Student Dashboard & Instructor Handover Dashboard (Issues #24 & #25)

### What they do
- **Student Dashboard (#24)**: One home screen for the student showing their 6-stage journey, next scheduled lesson (instructor, vehicle category, route, pickup, drop-off), credits & payments, pending documents, upcoming appointments, mastery, readiness, charts, recent instructor feedback, and unread notifications — strictly scoped to the logged-in student.
- **Instructor Learning Dashboard (#25)**: Shows assigned students, upcoming timetable slots with deep links to **Assess Lesson**, **Assign Resource**, and **Readiness Approval**, plus a **Cross-Instructor Handover Dossier** highlighting feedback written by *other* instructors (`instructor_id != actor.user_id`) and recurring weaknesses.

### Specific code to read
- **Backend Aggregation & Permissions — `backend/app/modules/dashboard/service.py` & `router.py`**
  - `build_student_dashboard` (`service.py:L430`) & `get_my_student_dashboard` (`router.py:L73`): `/api/v1/dashboard/student` reads the student ID strictly from the verified JWT token so a student can never spoof another student's ID.
  - `is_instructor_authorized_for_student` (`service.py:L515`): allows an instructor to view a student's handover dossier *only* if they are assigned to the student, scheduled for their next booking, or previously assessed them (blocks unrelated instructors with `403`!).
  - `_build_instructor_action_links` (`service.py:L488`): generates consistent deep-link URLs connecting the operations timetable directly to `/assessments` and `/learning/manage`.
  - `build_instructor_dashboard` (`service.py:L536`) & `build_instructor_student_handover` (`service.py:L642`): separates `feedback_from_other_instructors` from `prior_lesson_history` so handover notes jump out immediately.
- **Frontend Pages**:
  - `frontend/src/features/dashboard/StudentDashboardPage.jsx` (`L9`)
  - `frontend/src/features/dashboard/InstructorDashboardPage.jsx` (`L14`)
  - `frontend/src/features/scheduling/InstructorTimetablePage.jsx` (`L9`)

---

## 9. Database Migrations & Automated Tests (How to Verify Everything)

### Migrations Chain (`backend/migrations/versions/`)
All schema changes are strictly ordered off the shared baseline:
1. `0001_foundation.py` (from `core-licensing`)
2. `0002_learning_resources.py` — resources, enrolments, assignments, completions
3. `0003_learning_exams.py` — question bank, exams, attempts, answers
4. `0004_practical_assessments.py` — 2W/4W rubrics, lesson assessments, ratings, readiness
5. `0005_notifications.py` — notifications & external delivery logs
6. `0006_journey_snapshots.py` — lifecycle snapshots read model

### How the Test Suite Works (`backend/tests/`)
Every test file uses FastAPI's `TestClient` + an isolated in-memory SQLite database via `app.dependency_overrides[get_db]` so all **15 tests** run in ~2.5 seconds without needing Docker running:
- Run all backend tests:
  ```sh
  PYTHONPATH=backend .venv/bin/pytest backend/tests/ -v
  ```
- Verify PostgreSQL migration SQL without a live DB:
  ```sh
  cd backend && ../.venv/bin/alembic upgrade head --sql
  ```
- Verify frontend production build:
  ```sh
  cd frontend && npm run build
  ```

---

## 10. Recommended 30-Minute Study Order

If you want to quickly master everything you built, read these files in this exact order:
1. `backend/app/core/security.py` (3 min) — how JWT & roles work everywhere.
2. `backend/app/modules/learning/service.py` around `L268` and `L485` (5 min) — PDF security + assignment deduplication.
3. `backend/app/modules/learning/exam_service.py` around `L280` and `L404` (5 min) — anti-leak exam start + server grading + weak topics.
4. `backend/app/modules/assessments/service.py` around `L322` and `L423` (4 min) — separate mastery vs. driving-test readiness.
5. `backend/app/modules/notifications/service.py` around `L36` and `L85` + `backend/app/integrations/notifications.py` (5 min) — rollback-safe hooks + replaceable adapters.
6. `backend/app/modules/dashboard/service.py` around `L73`, `L430`, `L515`, `L642` (5 min) — 6-stage journey engine + student & instructor dashboards.
7. `frontend/src/app/routes.jsx` + `frontend/src/features/dashboard/JourneyProgress.jsx` + `ProgressCharts.jsx` (3 min) — how the React app shell and reusable visuals connect to the API.
