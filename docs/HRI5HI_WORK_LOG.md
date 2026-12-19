# FirstGear — Hri5hi Work Log (`feature/learning-progress`)

This document tracks every GitHub issue allotted to **Hri5hi** on the `feature/learning-progress` branch (branched from `origin/feature/core-licensing` foundation commit `461c427`), explaining **what was built**, **how it works**, **API & database contracts**, **UI screens**, and **how it integrates with teammates' branches**.

## Issue Progress Overview

| Issue | Title | Status |
|---|---|---|
| [#21](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/21) | Build the learning centre and resource assignments | Completed |
| [#22](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/22) | Implement quizzes, practice exams and learner’s licence mock tests | Pending |
| [#23](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/23) | Record practical skills, instructor feedback and driving readiness | Pending |
| [#26](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/26) | Implement in-app notifications and reminders | Pending |
| [#27](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/27) | Visualize journey stages and student progress | Pending |
| [#24](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/24) | Build the student dashboard and aggregate journey data | Pending |
| [#25](https://github.com/AdithyanandanArun/MakeaTon-Atreides/issues/25) | Build the instructor learning dashboard | Pending |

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
