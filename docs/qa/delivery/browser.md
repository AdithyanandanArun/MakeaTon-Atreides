# Delivery browser smoke test

On the isolated QA instance at `127.0.0.1:8195`, the mobile Chromium smoke test passed after the API and worker were healthy. It uses a 390 × 844 touch viewport and seeded manager, instructor and student accounts.

- Manager: Today, recovery queue, automatic booking and matching screens loaded without visible alerts.
- Instructor: dashboard and recovery report screen loaded; the staff-only unresolved queue was absent.
- Student: progress dashboard, matching preferences and automatic booking loaded without visible alerts.

Run with `FIRSTGEAR_DEMO_PASSWORD` set and `node frontend/tests/delivery.mjs`. The test signs in and checks read-only screens; it does not submit business changes. It does not verify actual recovery, matching, booking or calling mutations, or visual appearance across other screen sizes and browsers.
