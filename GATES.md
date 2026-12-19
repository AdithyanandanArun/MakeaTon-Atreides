# FirstGear V2 verification

[Additional requirements, verification and rollout limits](docs/qa/delivery/README.md)

This is a local integration snapshot. Use the [setup and test commands](README.md) and the [deployment runbook](docs/V2-operations.md) to reproduce it.

## Verified locally

- [x] The [scenario register](docs/qa/README.md) maps 50 cases to 30 verified, 19 partial and one untested on physical devices.
- [x] Chromium checked 103 route and role combinations at four widths. Firefox and Chromium verified school-week report downloads and out-of-order responses. See [browser evidence](docs/qa/web.md).
- [x] The [bounded load check](docs/qa/load.md) validated 149 reads at concurrency eight. The isolated Compose restore recovered database records and a test upload.

- [x] PostgreSQL migrations reach a single Alembic head, `v2_assurance`. Alembic reported no new upgrade operations.
- [x] The PostgreSQL-enabled backend run passed 191 tests with one Starlette test-client deprecation warning. The suite also uses isolated SQLite fixtures.
- [x] Fifteen concurrent trial requests shared eight vehicles. Eight bookings succeeded, seven conflicted and seven learners could find later availability. This test does not measure automatic offer delivery or sustained throughput.
- [x] Vite production build and Docker build passed. PostgreSQL, API and worker became healthy in an isolated Compose project. The packaged API returned a connected database health response. The HTTPS overlay passed Compose configuration validation.
- [x] Browser sign-in succeeded for administrator, manager, technical staff, instructor, student and parent. Checked the timetable, enrolment-to-invoice form prefill, reconciliation, invoice and receipt downloads, and parent invoice access. The backend regression also checks rejected access after guardian revocation.
- [x] Checked page width in a 390-pixel iframe for overview, scheduling, reports, admissions, fleet operations, callbacks, payroll and courses. Checked a simulated offline event and inspected the service worker cache. It held only the public offline document.

## Open before production

- [ ] Run the remaining [section 27 scenarios](SPEC.md#27-end-to-end-acceptance-and-regression-checklist) on representative persistent school data. Repeat restore and rollback drills against a copy of the intended deployment.
- [ ] Verify public HTTPS, real network loss, service worker upgrades, physical iOS and Android installation, accessibility and interaction counts. Benchmark throughput and latency at the target school size.
- [ ] Obtain school approval for declaration wording, tax and payroll treatment, cancellation rules and readiness thresholds. Review guardian account discovery and account recovery before rollout.
- [ ] Voice currently offers browser dictation, keyword navigation and manual callbacks. Conversational calling and audio handoff remain open. WhatsApp uses manual links. Public telephony, automated messaging, live GPS/ETA and official RTO submission have no verified external integration.
