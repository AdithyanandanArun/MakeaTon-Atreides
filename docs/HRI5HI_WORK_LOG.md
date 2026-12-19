# FirstGear — Hri5hi Work Log (`feature/learning-progress`)

This document tracks every GitHub issue allotted to **Hri5hi** on the `feature/learning-progress` branch (branched from `origin/feature/core-licensing` foundation commit `461c427`), explaining **what was built**, **how it works**, **API & database contracts**, **UI screens**, and **how it integrates with teammates' branches**.

## Issue Progress Overview

| Issue | Title | Status |
|---|---|---|
| [#21](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/21) | Build the learning centre and resource assignments | Completed |
| [#22](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/22) | Implement quizzes, practice exams and learner’s licence mock tests | Completed |
| [#23](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/23) | Record practical skills, instructor feedback and driving readiness | Completed |
| [#26](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/26) | Implement in-app notifications and reminders | Completed |
| [#27](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/27) | Visualize journey stages and student progress | Completed |
| [#24](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/24) | Build the student dashboard and aggregate journey data | Completed |
| [#25](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/25) | Build the instructor learning dashboard | Completed |

---

## Issue #21 — Build the learning centre and resource assignments

### What was built
1. **Shared JWT & Role Authorization (`backend/app/core/security.py`, `backend/app/api/dependencies.py`)**
   - Implemented strict Bearer JWT decoding (`PyJWT`) with canonical roles: `student`, `instructor`, `manager`, `technical_staff`, `admin`.
   - Added `CurrentUser`, `require_roles(...)`, and `assert_student_self_or_staff(...)` helpers.
   - No dummy fallback user is ever used: unauthenticated requests receive `401` with `WWW-Authenticate: Bearer`, and unauthorized roles or cross-student reads receive `403`.
   - **Teammate contract (Issue #2)**: Any JWT signed with `JWT_SECRET_KEY` carrying `sub`, `role`, `exp` (and optional `student_id`, `full_name`, `email`) works seamlessly across modules.

2. **Database Schema & Alembic Migration (`backend/app/modules/learning/models.py`, `backend/migrations/versions/0002_learning_resources.py`)**
   - `learning_resources`: stores all five resource types (`youtube`, `pdf`, `theory_lesson`, `traffic_rule`, `road_sign`), `vehicle_category` (`two_wheeler`, `four_wheeler`, `both`), `topic`, extracted `youtube_video_id`, private PDF metadata (`pdf_storage_key`, `pdf_filename`, `pdf_size_bytes`), `content_body`, road-sign metadata (`road_sign_code`, `road_sign_category`), and soft-archive flags.
   - `learning_course_enrolments`: lightweight bridge mapping `(student_id, course_id, vehicle_category, status)` so course assignments resolve automatically and stay decoupled until Issues #3 (registration) and #9 (courses) merge.
   - `learning_resource_assignments`: assigns a resource either directly to a `student_id` or to a `course_id`, enforced by a `CHECK` constraint and unique constraints per `(resource_id, student_id)` and `(resource_id, course_id)`.
   - `learning_resource_completions`: enforces **one canonical completion row per `(student_id, resource_id)`** via a unique constraint, preventing duplicate completion tracking even when a resource is assigned through multiple courses and directly to the student.

3. **Business Logic & Deduplication (`backend/app/modules/learning/service.py`)**
   - **YouTube validation**: accepts `youtube.com/watch?v=`, `youtu.be/`, `youtube.com/embed/`, and `youtube.com/shorts/` URLs and extracts the canonical 11-character video ID.
   - **Secure PDF handling**: verifies `.pdf` extension, MIME type, `%PDF-` magic header, and a 15 MB limit; writes files privately under `UPLOAD_DIR/learning_pdfs` using UUID keys and serves them only to authenticated callers.
   - **Overlap deduplication**: when listing a student's assigned resources, direct student assignments and all active enrolled-course assignments are merged by `resource_id`. Each resource appears **once**, displaying all `assignment_sources`, the earliest `due_at`, and the single completion record.
   - **Reusable summary helper**: `get_student_learning_summary(...)` computes `total_assigned`, `completed_count`, `in_progress_count`, `not_started_count`, and `completion_rate_pct` for downstream dashboards (#24, #25, #27).

4. **API Endpoints (`backend/app/modules/learning/router.py`, mounted under `/api/v1/learning`)**
   - `POST /api/v1/learning/resources` — create resource (instructor, manager, technical_staff, admin)
   - `GET /api/v1/learning/resources` — paginated resource catalog with type/category/topic/search filters
   - `GET /api/v1/learning/resources/{resource_id}` — fetch one resource
   - `PATCH /api/v1/learning/resources/{resource_id}` — update resource (author roles)
   - `DELETE /api/v1/learning/resources/{resource_id}` — soft-archive resource (author roles)
   - `POST /api/v1/learning/resources/{resource_id}/pdf` — upload private PDF (author roles)
   - `GET /api/v1/learning/resources/{resource_id}/pdf` — authenticated PDF download
   - `POST /api/v1/learning/enrolments` & `GET /api/v1/learning/enrolments` — sync/list student course enrolments
   - `POST /api/v1/learning/assignments`, `GET /api/v1/learning/assignments`, `DELETE /api/v1/learning/assignments/{assignment_id}` — manage student/course assignments
   - `GET /api/v1/learning/students/{student_id}/resources` — deduplicated student feed with completion state
   - `GET /api/v1/learning/students/{student_id}/summary` — student learning completion summary
   - `PUT /api/v1/learning/students/{student_id}/completions/{resource_id}` — update completion progress

5. **Frontend UI (`frontend/src/features/learning/`, `frontend/src/context/AuthContext.jsx`, `frontend/src/app/routes.jsx`)**
   - `ResourceAdminPage.jsx` (`/learning/manage`): staff authoring UI for all 5 resource types + PDF upload, library filtering/archiving, student/course assignment, and course-enrolment linking.
   - `LearningCentrePage.jsx` (`/learning`): student view with completion KPI cards, type/status filters, deduplicated resource cards showing assignment sources, embedded privacy-enhanced YouTube viewer (`youtube-nocookie.com`), authenticated PDF download, theory/road-sign reader, and progress buttons.
   - `AuthContext.jsx` & header `SessionTokenBar`: stores bearer JWT in `sessionStorage` so authenticated routes work immediately and will plug straight into Issue #2's Sign-In page.

6. **Verification**
   - Added `backend/tests/test_learning_centre.py` covering RBAC (`401`/`403`), all resource types, YouTube & PDF validation, private PDF download, duplicate assignment rejection (`409`), overlapping course + direct assignment deduplication, and single-record completion tracking.
   - Verified `pytest` (all tests pass), `alembic upgrade head --sql` (clean DDL from `0001_foundation` -> `0002_learning_resources`), and `npm run build` (clean production bundle).

---

## Issue #22 — Implement quizzes, practice exams and learner’s licence mock tests

### What was built
1. **Question Bank & Exam Schema (`backend/app/modules/learning/models.py`, `backend/migrations/versions/0003_learning_exams.py`)**
   - `learning_questions`: stores `mcq` and `road_sign` questions, answer options (`JSON`), server-only `correct_option_index`, `explanation`, `topic`, `vehicle_category`, `difficulty`, and optional `road_sign_code` / `road_sign_image_url`.
   - `learning_exams` & `learning_exam_questions`: defines ordered `road_sign_quiz`, `practice_exam`, and `ll_mock_test` assessments with `time_limit_minutes` and `pass_score_pct`.
   - `learning_exam_attempts` & `learning_exam_answers`: retains every attempt (`in_progress`, `submitted`, `timed_out`), timestamps (`started_at`, `expires_at`, `submitted_at`), server-graded score, pass status, and per-question answers with topic snapshots.

2. **Server-Side Grading, Anti-Leak & Weak-Topic Analytics (`backend/app/modules/learning/exam_service.py`)**
   - **Zero answer leakage**: students cannot access `GET /api/v1/learning/questions` (`403`), and starting or fetching an `in_progress` attempt returns `ExamQuestionPrompt` without `correct_option_index` or `explanation`.
   - **Authoritative server grading**: `POST /api/v1/learning/attempts/{attempt_id}/submit` validates option indices, detects expired timers (`timed_out`), scores against database answer keys, blocks re-submission (`409`), and reveals per-question explanations + topic breakdown.
   - **Theory progress contract (`get_student_theory_progress`)**: publishes `average_score_pct`, `best_score_pct`, `best_mock_test_score_pct`, `mock_test_passed`, `ll_theory_ready`, full `topic_performance`, and `weak_topics` (< 70% accuracy) for students, licensing eligibility checks, and staff dashboards (#24, #25, #27).

3. **API Endpoints (`backend/app/modules/learning/router.py`)**
   - `POST /api/v1/learning/questions`, `GET /api/v1/learning/questions`, `PATCH /api/v1/learning/questions/{question_id}` — staff question bank CRUD.
   - `POST /api/v1/learning/exams`, `GET /api/v1/learning/exams`, `GET /api/v1/learning/exams/{exam_id}` — manage & browse quizzes, practice exams, and LL mock tests.
   - `POST /api/v1/learning/exams/{exam_id}/attempts` — start a timed attempt.
   - `POST /api/v1/learning/attempts/{attempt_id}/submit` — grade on server & return explanations.
   - `GET /api/v1/learning/attempts/{attempt_id}` — resume in-progress or review graded attempt.
   - `GET /api/v1/learning/students/{student_id}/attempts` — paginated historical attempts.
   - `GET /api/v1/learning/students/{student_id}/theory-progress` — weak topics & LL theory readiness summary.

4. **Frontend UI (`frontend/src/features/learning/AssessmentPage.jsx`, `frontend/src/app/routes.jsx`)**
   - Added `/learning/exams` with theory readiness summary cards, weak-topic badges, live countdown exam runner with auto-submit on expiry, graded explanation review, attempt history, and a staff Question Bank & Exam Builder tab.

5. **Verification**
   - Added `backend/tests/test_learning_exams.py` testing question-bank RBAC, hidden answer keys prior to submission, server-side grading, explanation reveal, duplicate submit blocking (`409`), timer expiry (`timed_out`), weak-topic calculation, and LL mock test readiness.
   - Verified `pytest` (7/7 passed), `alembic upgrade head --sql` (`0002_learning_resources` -> `0003_learning_exams`), and `npm run build`.

---

## Issue #23 — Record practical skills, instructor feedback and driving readiness

### What was built
1. **Skill Rubrics, Assessments & Readiness Schema (`backend/app/modules/assessments/models.py`, `backend/migrations/versions/0004_practical_assessments.py`)**
   - `skill_rubric_items`: weighted 2W (5 default skills) and 4W (6 default skills) practical skill rubrics, extensible by managers/technical staff.
   - `lesson_assessments`: persisted strictly against completed lessons (`lesson_status = 'completed'` enforced by validation & DB `CHECK` constraint) with unique `(lesson_id, student_id)`, storing `instructor_id`, `instructor_name`, `objectives`, `weaknesses`, `feedback`, `next_lesson_focus`, and `test_recommendation`.
   - `lesson_skill_ratings`: 1–5 skill scores per rubric item per completed lesson.
   - `driving_readiness_records`: explicit driving-test readiness approvals/deferrals (`not_ready`, `in_review`, `ready_for_test`, `deferred`) storing rationale, approver, source assessment link, and `mastery_snapshot_pct`.

2. **Cross-Instructor Handover & Separate Mastery vs. Readiness (`backend/app/modules/assessments/service.py`)**
   - Any authorized instructor or staff member can inspect prior assessments across instructors (`GET /api/v1/assessments/students/{student_id}/lessons`) including recurring weakness frequencies and next-lesson focus notes.
   - **Mastery (`get_student_mastery`)** computes weighted overall mastery % (0–100%), per-skill latest/average scores, trend (`improving` / `steady` / `declining`), and weak skills (`score <= 2` or average `< 3.0`).
   - **Readiness (`get_student_readiness`)** is calculated **independently** from mastery so 100% skill mastery does not automatically mark a student `ready_for_test` until an authorized instructor/manager records a formal readiness approval; exposed for licensing (#6), operations, and dashboards (#24, #25, #27).

3. **API Endpoints (`backend/app/modules/assessments/router.py`, mounted under `/api/v1/assessments`)**
   - `GET /api/v1/assessments/rubrics` & `POST /api/v1/assessments/rubrics` — list/add 2W & 4W rubric items.
   - `POST /api/v1/assessments/lessons` — persist assessment against a completed lesson (instructor, manager, admin).
   - `GET /api/v1/assessments/students/{student_id}/lessons` — paginated cross-instructor handover history.
   - `GET /api/v1/assessments/students/{student_id}/mastery` — separate weighted skill mastery & recurring weaknesses.
   - `POST /api/v1/assessments/students/{student_id}/readiness` & `GET /api/v1/assessments/students/{student_id}/readiness` — record & publish driving-test readiness decisions.

4. **Frontend UI (`frontend/src/features/assessments/LessonAssessmentPage.jsx`, `frontend/src/app/routes.jsx`)**
   - Added `/assessments` supporting query deep-links (`?student_id=...&lesson_id=...&vehicle_category=...`), side-by-side Practical Mastery & Driving Test Readiness panels, interactive 1–5 rubric scoring form, explicit readiness decision form, and full cross-instructor handover history.

5. **Verification**
   - Added `backend/tests/test_practical_assessments.py` testing default 2W/4W rubrics, non-completed lesson rejection (`422`), category mismatch rejection (`422`), duplicate lesson assessment blocking (`409`), cross-instructor handover & improving trends, strict separation between 100% mastery and readiness approval, and student self-isolation (`403`).
   - Verified `pytest` (9/9 passed), `alembic upgrade head --sql` (`0003_learning_exams` -> `0004_practical_assessments`), and `npm run build`.

---

## Issue #26 — Implement in-app notifications and reminders

### What was built
1. **Replaceable External Adapters (`backend/app/integrations/notifications.py`)**
   - Defined `NotificationChannelAdapter` protocol, `DeliveryMessage`, `DeliveryResult`, and `NotificationAdapterRegistry`.
   - Shipped zero-dependency `NoOpChannelAdapter` defaults for `email`, `sms`, and `whatsapp` so all core workflows run without external providers while allowing drop-in provider replacement via `adapter_registry.register(...)`.

2. **Database Schema & Alembic Migration (`backend/app/modules/notifications/models.py`, `backend/migrations/versions/0005_notifications.py`)**
   - `notifications`: stores recipient-scoped alerts for all 8 coordinated lifecycle event types (`registration`, `document_review`, `resource_assignment`, `lesson_booking`, `lesson_cancellation`, `instructor_reassignment`, `test_appointment`, `payment_reminder`), structured JSON `payload`, unique `dedupe_key`, and read timestamps.
   - `notification_deliveries`: logs optional external dispatch outcomes (`pending`, `sent`, `skipped`, `failed`) per `(notification_id, channel)`.

3. **Rollback-Safe Transactional Staging & Deduplication (`backend/app/modules/notifications/service.py`)**
   - `stage_notification(db, ...)` inserts the in-app notification inside the caller's active SQLAlchemy transaction and attaches `after_commit` / `after_rollback` listeners on the session.
   - If the business transaction (booking, document review, payment, etc.) **rolls back**, the in-app notification row rolls back automatically AND all queued external adapter dispatches are discarded — zero phantom alerts ever fire.
   - Re-sending with an existing `dedupe_key` returns `deduplicated=True` without creating duplicate rows or re-firing external channels.

4. **API Endpoints (`backend/app/modules/notifications/router.py`, mounted under `/api/v1/notifications`)**
   - `GET /api/v1/notifications` — paginated user notification centre (`unread_only`, `event_type` filters).
   - `GET /api/v1/notifications/unread-count` — fast header badge count.
   - `PATCH /api/v1/notifications/{notification_id}/read` & `POST /api/v1/notifications/read-all` — recipient-scoped read controls.
   - `POST /api/v1/notifications/events` — staff/system idempotent event & reminder emitter.
   - `GET /api/v1/notifications/adapters` — inspect configured optional email/SMS/WhatsApp adapters.

5. **Frontend UI (`frontend/src/features/notifications/NotificationCentrePage.jsx`, `frontend/src/app/routes.jsx`)**
   - Added `/notifications` with event-type & unread filters, Mark Read / Mark All Read, deep-link action buttons, staff reminder composer with `dedupe_key`, adapter status panel, and live unread badge in the top navigation bar.

6. **Verification**
   - Added `backend/tests/test_notifications.py` verifying deduplication, per-user isolation (`403`), **transaction rollback safety** (0 DB rows and 0 external calls on rollback), post-commit external delivery, and replaceable adapters.
   - Verified `pytest` (11/11 passed), `alembic upgrade head --sql` (`0004_practical_assessments` -> `0005_notifications`), and `npm run build`.

---

## Issue #27 — Visualize journey stages and student progress

### What was built
1. **Cross-Module Lifecycle Snapshot Model (`backend/app/modules/dashboard/models.py`, `backend/migrations/versions/0006_journey_snapshots.py`)**
   - Added `student_lifecycle_snapshots` to store synced registration, document verification, learner's licence, practical lesson counts, driving test attempts/results, licence issuance, next booking, and billing credits from licensing and operations modules.

2. **Six-Stage Journey Engine & Progress Reports (`backend/app/modules/dashboard/service.py`, `backend/app/modules/dashboard/router.py`)**
   - Derives the canonical 6 stages: `registration`, `documents`, `learners_licence`, `practical_training`, `driving_test`, and `licence_issuance`, each with `completed` / `current` / `attention_needed` / `upcoming` state, attempt counters, repeat-attempt flags (`is_repeat_attempt`), and actionable `pending_actions`.
   - Gracefully handles **brand-new enrolments** and **missing external data** without failing, returning helpful `data_completeness_notes`.
   - Endpoints under `/api/v1/dashboard`:
     - `PUT /api/v1/dashboard/students/{student_id}/lifecycle` — sync external lifecycle/booking/billing snapshot (staff).
     - `GET /api/v1/dashboard/students/{student_id}/journey` — reusable 6-stage journey tracker payload.
     - `GET /api/v1/dashboard/students/{student_id}/progress-report` — full student progress report including 6 stages, lesson counts, skill & theory chart series, assessment history, and separate theory & driving-test readiness indicators.

3. **Reusable Visual Components (`frontend/src/features/dashboard/`)**
   - `JourneyProgress.jsx`: reusable 6-stage visual stepper with repeat-attempt indicators, overall progress bar, and pending actions panel (embedded in dashboards #24/#25 and reports).
   - `ProgressCharts.jsx`: reusable `<SkillMasteryChart />` and `<TheoryScoreChart />` SVG/Tailwind visualizations with graceful empty states.
   - `StudentProgressReportPage.jsx` (`/progress-report`): printable student progress report view.

4. **Verification**
   - Added `backend/tests/test_journey_progress.py` covering brand-new enrolments with missing data, repeat LL & driving-test attempts, chart series population, full 6/6 completion, and student self-isolation (`403`).
   - Verified `pytest` (13/13 passed), `alembic upgrade head --sql` (`0005_notifications` -> `0006_journey_snapshots`), and `npm run build`.

---

## Issue #24 — Build the student dashboard and aggregate journey data

### What was built
1. **Student Dashboard Aggregation API (`backend/app/modules/dashboard/schemas.py`, `service.py`, `router.py`)**
   - Added `StudentDashboardRead` and `build_student_dashboard(...)` combining:
     - Six-stage journey tracker & pending actions (#27).
     - Registration status, pending documents, learner's licence status/number, driving test status/result, and upcoming appointments.
     - Next practical lesson booking card (`scheduled_at`, instructor, vehicle category, training route, pickup point, drop-off point).
     - Lesson credits & payment summary (`total_credits`, `used_credits`, `remaining_credits`, `amount_paid`, `amount_due`).
     - Completed lessons, theory progress, practical skill mastery, separate driving readiness, skill & theory charts, recent instructor feedback, and unread notification count.
   - Endpoints:
     - `GET /api/v1/dashboard/student` — strictly self-scoped to the authenticated student's JWT (`403` for non-students).
     - `GET /api/v1/dashboard/students/{student_id}/summary` — enforces `assert_student_self_or_staff` so students can never view another student's data.

2. **Frontend Student Dashboard (`frontend/src/features/dashboard/StudentDashboardPage.jsx`, `routes.jsx`)**
   - Added `/dashboard/student` embedding `<JourneyProgress />`, Next Scheduled Lesson card (route/pickup/drop-off/instructor), Credits & Payments card, Documents/Licence/Appointments card, KPI strip, `<SkillMasteryChart />`, `<TheoryScoreChart />`, and Recent Instructor Feedback with quick links.

3. **Verification**
   - Added `backend/tests/test_student_dashboard.py` verifying full cross-domain aggregation and strict student self-isolation (`403`).
   - Verified `pytest` (14/14 passed) and `npm run build`.

---

## Issue #25 — Build the instructor learning dashboard

### What was built
1. **Instructor Learning Dashboard & Handover API (`backend/app/modules/dashboard/schemas.py`, `service.py`, `router.py`)**
   - `GET /api/v1/dashboard/instructor` & `GET /api/v1/dashboard/instructors/{instructor_id}`:
     - Returns the instructor's assigned students with journey stage, mastery %, readiness status, weak topics, recurring weaknesses, prior lesson count, and `other_instructors_feedback_count`.
     - Includes `upcoming_timetable` slots showing route, pickup, drop-off, student weaknesses, and direct workflow action links (`assessment_url`, `assign_resource_url`, `readiness_url`, `progress_report_url`).
   - `GET /api/v1/dashboard/instructor/students/{student_id}/handover`:
     - Exposes full prior lesson history, explicitly separated `feedback_from_other_instructors`, weak practical skills, recurring weaknesses, weak theory topics, compact journey progress, and action links.
   - **Strict Instructor Permissions**:
     - Students and `technical_staff` are denied (`403`).
     - An instructor cannot read another instructor's dashboard (`403`), while managers/admins can.
     - An instructor can only access handover records for students assigned to them, scheduled with them, or previously assessed by them (`403` for unrelated instructors).

2. **Frontend UI (`frontend/src/features/dashboard/InstructorDashboardPage.jsx`, `frontend/src/features/scheduling/InstructorTimetablePage.jsx`, `frontend/src/features/learning/ResourceAdminPage.jsx`, `frontend/src/app/routes.jsx`)**
   - Added `/dashboard/instructor` featuring the Upcoming Operations Timetable quick-strip, Assigned Students roster, and interactive Cross-Instructor Handover Dossier panel.
   - Added `/instructor/timetable` linking each scheduled slot directly to Handover Notes, Lesson Assessments (`/assessments?student_id=...&lesson_id=...`), Resource Assignment (`/learning/manage?student_id=...`), and Readiness Approval (`/assessments?student_id=...#readiness`).
   - Enhanced `ResourceAdminPage.jsx` to pre-fill the individual student assignment form from `?student_id=...` deep links.

3. **Verification**
   - Added `backend/tests/test_instructor_dashboard.py` testing role restrictions (`403`), roster isolation, unrelated-instructor denial, and end-to-end handover from Instructor A to Instructor B with timetable deep links.
   - Verified full test suite (`pytest` — **15/15 passed**), full Alembic chain (`0001_foundation` -> `0006_journey_snapshots`), and production frontend build (`npm run build`).

---

## Cross-Branch Coordination Summary (for `core-licensing` & `operations-scheduling`)

- **Alembic Migration Chain**: `0001_foundation` -> `0002_learning_resources` -> `0003_learning_exams` -> `0004_practical_assessments` -> `0005_notifications` -> `0006_journey_snapshots`.
- **Shared JWT Contract (`backend/app/core/security.py`)**: Bearer JWT signed with `JWT_SECRET_KEY` containing `sub`, `role` (`student` | `instructor` | `manager` | `technical_staff` | `admin`), `exp`, and optional `student_id`, `full_name`, `email`.
- **Licensing / Operations Consumption Contracts**:
  - Theory readiness: `GET /api/v1/learning/students/{student_id}/theory-progress` (`ll_theory_ready`, `mock_test_passed`, `weak_topics`).
  - Driving-test readiness: `GET /api/v1/assessments/students/{student_id}/readiness` (`readiness_status`, `is_recommended_for_driving_test`, `overall_mastery_pct`).
  - Transactional notifications: call `app.modules.notifications.service.stage_notification(db, NotificationCreate(...))` inside any SQLAlchemy transaction; alerts fire only after `db.commit()` and never on rollback.
  - Dashboard lifecycle sync: `PUT /api/v1/dashboard/students/{student_id}/lifecycle` (or call `upsert_lifecycle_snapshot` directly from registration/licensing/scheduling/billing services).
