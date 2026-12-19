# FirstGear additional acceptance
Mode: orchestrated. Branch test. Base 328d786. API owns permissions and decisions.
- [ ] D1 enquiry to paid registration, single-use temporary credential, document reuse and dated milestones
- [x] D2 three-hour boundaries, lesson durations, last seat and credit races, coach and vehicle conflicts
- [ ] D3 licence, vehicle costs, receipts and pay reconcile to one source each
- [ ] D4 deadline, consent, provider failure, callback retries and exact provisional expiry
- [x] Restore a demo copy, migrate and compare historic rows and constraints
- [x] Run PostgreSQL tests and React production build
- [ ] Exercise mobile learner, instructor and manager workflows and independently retest

## Mandatory extension

- [ ] P0 Physical sessions, individual driving turns, 135-minute car occupation and configurable buffers
- [x] P0 Service simulation only, preselected instructors. Monday 07:00 simulation, 15 claims, sick coach, unavailable vehicle, waiting list
- [ ] P0 Ranked disruption recovery, emergency reserves, approval and credit safeguards
- [ ] P0 Idempotent writes, approved instalments and separate GST and public fees
- [ ] P1 Live operations, clocks, teaching, incident history, claims and payroll
- [ ] P1 Persistent jobs, safe logs and worker recovery, dashboards, route history
- [ ] P1 Eight milestones, assessment drafts and mobile network recovery
- [ ] P2 Provider checkout and signed payment events, AI calls and GPS fallback
- [ ] Verify build, full PostgreSQL suite, schema, browser matrix, replica and provider limits


## Evidence and scope

A checked item is limited to its stated test scope. Unchecked rows include partially delivered features. See [delivery review](../../docs/qa/delivery/README.md) for per-module tests, permission boundaries, assumptions and open acceptance items.

- [x] Same-key PostgreSQL replay serialized by actor
- [x] Three 45-minute car turns retained through grouped batch reassignment
- [x] Confirmed mobile navigation for learner, instructor and manager
- [x] Hosted payment signature adapter tests, no external money movement
- [x] Worker retry, exhausted lease and synthetic clock coverage
- [ ] Live payment refunds, telephony, physical mobile hardware and school-side acceptance
