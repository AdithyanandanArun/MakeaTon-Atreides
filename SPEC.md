# FirstGear V2 — Complete Product and Engineering Specification

**Product:** FirstGear Driving School Management System  
**Context:** Odoo × Make-A-Ton finale  
**Document purpose:** Single source of truth for the V2 consolidation branch, implementation, testing and judging.  
**Target:** A mobile-first, installable web application and desktop web ERP that handles the complete driving-school lifecycle, including normal operations, peak demand and unexpected disruptions.

## 1. Product objective and scope

Build one unified, scalable driving-school management platform that takes a learner from the first enquiry or walk-in visit through enrolment, training, payments, assessment, licence applications, test results and post-course follow-up. It must also support the school’s day-to-day resource allocation, staff, fleet, expenses, payroll and business reporting.

The original `Driving_School_Management_System.pdf` (five pages) is the minimum requirements baseline. The earlier FirstGear MVP and the agreed Phase 2 additions extend that baseline; neither replaces it. The figures and named situations in the brief are examples and initial configuration, not hardcoded limits or special-case workflows.

### Non-negotiable product principles

- **End-to-end functionality:** Every operation must produce the appropriate downstream effects in other modules. For example, a vehicle breakdown changes availability, affected bookings, student communications, expense history and analytics.
- **General-purpose behaviour:** Any valid student, course, instructor, vehicle, date, route, payment or incident must work using the same underlying business rules.
- **Mobile first:** Design for phones first, including an installable home-screen web app; the desktop web experience must also be fully usable and feature-complete.
- **Minimal effort:** Frequent actions should take two or three meaningful clicks/taps, and ordinary workflows must require no more than five navigational/action clicks or taps, excluding unavoidable typing, document selection, authentication and legally required confirmations. Complex forms should be consolidated into one workspace rather than spread over unnecessary screens.
- **Real data:** All business state, reports, notifications and progress indicators must come from the database and actual events, not hardcoded examples.
- **Reliability:** Enforce permissions, eligibility, booking conflicts, financial rules and state transitions at the backend and database levels.
- **Independent core:** Core operations must work without optional third-party APIs. External integrations must be replaceable and clearly identified.
- **Preservation:** Keep working MVP functionality and historical records. Audit the existing code before deciding what to reuse, refactor or replace. Do not silently remove requirements.
- **Simplicity:** Prefer a well-structured modular monolith over unnecessary infrastructure. Every feature should be understandable and defensible by the team.

### Initial school configuration from the brief

| Parameter | Seed/default value |
|---|---|
| Location | Pune (scenario in the brief) |
| New learners | Approximately 120 per month |
| Dual-control cars | 12 |
| Scooters | 6 |
| Instructors | 10 |
| Operating hours | 06:00–20:00 |
| Shifts | Morning and evening |
| Late cancellation | Less than three hours before a lesson consumes one credit |
| Additional lesson price | Configurable; ₹450 is the brief’s example |
| Lesson reminder | Day before the lesson |
| Driving test wait | At least 30 days after learner’s licence issuance, as specified in the brief |
| Learner’s licence validity | Six months, as specified in the brief |

Support changing these configurations without changing application source code. Legal and tax settings must be validated for real deployment; the licence rules here are the hackathon brief’s requirements.

## 2. Mobile-first, installable web app (PWA)

FirstGear must be accessible through an ordinary browser and installable to a phone’s home screen as a Progressive Web App (PWA). A separate native app is not required for this version.

### 2.1 Mobile experience

- Design the primary layouts for phone screens before adapting them to larger screens. All six roles must be usable on phones, not only students.
- Make booking, lesson assessments, registration, document uploads, payments, incident reporting and communication comfortable on a phone using one hand where practical.
- Use role-specific bottom navigation or compact navigation for frequent destinations, with a clear route to less frequently used functions. Keep primary actions easy to reach.
- Avoid horizontal scrolling, tiny controls, desktop tables squeezed onto small screens, nested dialogs and long navigation chains. Use cards, responsive lists, filters and expandable details when appropriate.
- Use accessible touch targets (aim for at least 44 × 44 CSS pixels), legible typography, sufficient contrast, labelled controls and visible focus states.
- Support device camera/file picker for documents and photos, mobile signature input, location permissions where needed, and the device share sheet or copy-link fallback for routes.
- Respect safe areas, the on-screen keyboard, orientation changes and variable mobile viewport heights. Keep form actions accessible without obscuring inputs.
- Test on iOS Safari, Android Chrome and desktop browsers; verify both browser and installed home-screen modes.

### 2.2 Installability and home-screen mode

- Provide a valid web app manifest with app name, short name, icons (including maskable icons), theme/background colours, start URL, scope and standalone display configuration.
- Serve production over HTTPS and register a service worker with a controlled version/update strategy.
- Support Add to Home Screen on iOS and installation on supported Android/desktop browsers. Offer concise platform-appropriate installation guidance; do not assume all browsers expose an install prompt.
- On launch from the home screen, show the correct authenticated, role-specific dashboard or login screen. Preserve deep links to bookings, resources and notifications when permitted.
- Make the installed app visually consistent with the browser app, including safe-area handling, standalone navigation and back behaviour.
- Provide a lightweight offline shell and clear offline/reconnecting states. Do not falsely confirm bookings, payments or other mutations while offline. Revalidate server state when reconnected.
- Do not cache sensitive student documents, payment information or private authenticated API responses indiscriminately. Clear user-specific client state on logout and prevent cross-account data leakage.
- Keep service-worker updates from interrupting active forms or critical transactions; prompt or reload safely when needed.
- Push notifications may be added where supported and permitted, but the application must retain an independent in-app notification system. Browser/OS support is not uniform; do not promise background GPS or push delivery on every device.

### 2.3 Full desktop web experience

- Every core feature must work in a normal desktop browser without installation.
- Use responsive desktop layouts with sidebar navigation, wider calendars, searchable tables, bulk management and analytics views where useful.
- Share the same routes, components, API contracts, permissions and business logic between mobile and desktop. No separate reduced-functionality mobile product.
- Support keyboard navigation and accessible controls on desktop. Do not require touch-only gestures or device-specific APIs for core actions.

## 3. UX and interaction budget

The application should require minimal thinking, navigation and repeated data entry. A user should immediately understand what needs attention and what to do next.

### Design requirements

- One coherent design system: typography, spacing, colours, form controls, buttons, status chips, tables, cards and feedback states.
- Contextual quick actions from dashboards, timetables, student profiles, incidents and search results.
- Prefill known student, course, instructor, payment and document information. Reuse saved locations and preferences.
- Use sensible defaults, searchable selectors, clear status labels, progressive disclosure and inline editing where appropriate.
- Present the most relevant action first; avoid duplicate menus, unnecessary confirmation screens, hidden actions and multi-page wizards for simple tasks.
- Provide clear loading, empty, success, error, conflict and permission-denied states, with actionable recovery suggestions.
- Support global or role-scoped search for students, bookings, vehicles and records without exposing unauthorized information.
- Make dangerous or irreversible operations explicit; efficiency must not bypass permissions, payment confirmation, legal requirements or safety checks.

### Measurable interaction targets

Count taps/clicks from the relevant role dashboard or context page to the completed action. Count meaningful navigation, selections and confirmations; do not count typing individual characters or required document picker/system permission interactions. Measure both mobile and desktop flows. The goal is **2–3 interactions for frequent operations and a maximum of 5 for ordinary workflows**. Complex regulated workflows should use a single consolidated workspace; document any unavoidable exception and explain why.

| Workflow | Target interactions |
|---|---:|
| View next lesson or current licence status | 1–2 |
| Book a lesson using saved preferences | 2–3 |
| Reschedule a lesson | 3 |
| Cancel a lesson with clear credit policy | 2–3 |
| Accept a booking request | 1–2 |
| Start a practice quiz | 2 |
| Open assigned learning resource | 1–2 |
| Assign resources | 2–3 |
| Record lesson attendance and assessment | 2–3, excluding data entry |
| Find a student and view history | 1–2 |
| Create a walk-in enrolment | Up to 5, excluding data entry/signature |
| Record a payment | 2–3, excluding data entry |
| Report vehicle breakdown | 2–3 |
| Resolve affected bookings | Up to 5 for a normal reassignment |
| Record fuel or maintenance expense | 2–3, excluding data entry |
| View or export a business report | 1–3 |
| Prepare an RTO application | Up to 5 within FirstGear, excluding required external portal steps |

Validate representative interaction counts before release. Avoid interpreting the target as permission to skip necessary data collection or validation.

## 4. Authentication, user management and permissions

Support six roles with backend-enforced role and object-level permissions.

| Role | Responsibilities |
|---|---|
| Student | Enrolment, bookings, lessons, learning, payments and licence progress |
| Parent | Authorized read-only access to a linked student’s progress, schedule, results and appropriate payment information |
| Instructor | Assigned lessons/students, availability, booking decisions, assessments, resource assignments and communication |
| Technical staff | Enquiries, documents, enrolment verification, office timetable, RTO calendar and licence administration |
| Manager | Admissions, staff and instructor administration, fleet, scheduling, incidents, finances and daily operations |
| Owner | Business performance, financial reports, configuration and administrative oversight |

- Student self-registration and staff-assisted account creation.
- Parent-assisted enrolment and explicit student-authorized parent relationships.
- Allow a student profile without a login account, followed by secure account activation/invitation. Do not require a student to invent an email or share a staff password.
- Secure login, password hashing, session/token management, password changes and account recovery appropriate to the deployment.
- Searchable user directory; account deactivation and revocation of access without deleting history.
- Managers can configure staff permissions, while privileged actions remain restricted and audited.
- Restrict student records, documents, invoices, GPS data and instructor history by role and relationship. Students see availability without other students’ identities.
- Separate person, account, learner profile, parent relationship and payer records where appropriate. A parent or payer is not automatically the learner.

## 5. Enquiry CRM and walk-in management

Capture leads from phone calls, walk-ins, WhatsApp, website forms and parents enquiring on behalf of learners, even if no user account exists.

- Store contact details, lead source, course/vehicle preference, existing licence status, timing and pickup preferences, enquiry date and assigned staff member.
- Track lead status, follow-ups, callback reminders, notes, trials, conversions, lost enquiries and reasons.
- Search for existing people by appropriate identifiers before creating a new record; handle duplicate candidates safely.
- Staff can create an enquiry, schedule a trial, convert an enquiry or trial into an enrolment, or register a learner directly.
- Support multiple trial bookings, leads who never convert and returning learners without losing the original enquiry history.
- Calculate enquiry-to-enrolment and trial-to-enrolment conversion from real records using documented definitions.

**Flow:** Enquiry → trial (optional) or direct admission → reuse profile → verify documents/signature → enrolment → billing → active student.

## 6. Student registration and membership

A manager or authorized staff member must be able to complete admission for a walk-in learner or a parent enrolling their son/daughter.

- Create or reuse learner profiles; optionally create a login account and issue secure activation instructions.
- Support self-registration, parent-assisted registration, walk-ins, direct enrolment, trial conversion and returning students.
- Collect ID, address proof, photos and relevant licence documents once; reuse them for subsequent enrolments and RTO workflows.
- Track document type, verification state, expiry where applicable, rejection reasons and replacement versions. Restrict access and preserve history.
- Provide a mobile digital signature pad and a versioned signed enrolment form/record with timestamp and signer identity.
- Assign courses and record the initial payment or instalment plan without re-entering the same information.
- Maintain explicit registration/enrolment statuses and a student-facing progress tracker with next actions, missing requirements and upcoming appointments.
- Search and view complete authorized student history across courses, bookings, assessments, payments, documents and licence applications.
- Support two-wheeler, four-wheeler, both, trial and refresher entry paths. Both creates independent enrolments/credit balances under one learner profile.

## 7. Configurable course and enrolment engine

### Seed courses from the original brief

| Course | Price | Practical lessons | Included services |
|---|---:|---|---|
| Two-Wheeler | ₹3,500 | 10 × 30 minutes | Scooter training and road-sign class |
| Car Learner | ₹7,500 | 20 × 45 minutes | Dual-control car, home pickup, theory classes, 4 simulator sessions |
| Car + Licence | ₹10,500 | 20 × 45 minutes | All Car Learner inclusions, licence forms assistance, RTO test booking, school car on test day |
| Refresher | ₹700 per lesson | 60 minutes per lesson | For existing driving licence holders |

- Separate course templates/versions, purchased enrolments, lesson credit balances and actual bookings.
- Allow managers to create, edit and deactivate courses with configurable prices, vehicle categories, durations, lesson counts, included services, theory/simulator components and prerequisites.
- Define configurable curricula, skills, session objectives and optional learning resources.
- Preserve the purchased terms and prices of existing enrolments after catalogue changes.
- Support multiple courses per learner, pay-per-session packages and configurable paid additional lessons.
- Track separate credits for practical and other lesson types when applicable; never conflate credits with skill mastery.
- Handle course completion, cancellation/adjustment policies, returning learners and post-course offers without hardcoded course-specific screens.

## 8. Central scheduling and resource allocation

Use one central scheduling engine and timetable for all roles. All booking paths, including voice and staff actions, must use the same service.

### Availability constraints

- School operating hours and exceptions/holidays.
- Student availability, preferences, existing bookings and eligibility.
- Instructor shifts, leave, qualifications, supported vehicle categories and preferences (including a woman instructor preference where requested).
- Vehicle category, availability, maintenance, breakdown and required document validity.
- Course lesson duration, enrolment credit availability and trial/refresher rules.
- Pickup/drop-off requirements, route compatibility and travel/buffer time where applicable.
- Existing reservations for instructor, student, vehicle, simulator, theory capacity or test-day resources.

### Workflows

- Students view current available slots, request a session, select preferred instructor, reschedule or cancel.
- Instructors accept requests or propose alternate times; staff/managers can allocate, reassign and manage shifts/blocks without bypassing validation.
- Use an explicit booking state machine. Preserve request and reschedule history. Recheck eligibility and all resource conflicts when confirming or moving a booking.
- Confirming/rescheduling must be atomic; failure to reserve a replacement must not silently lose the original booking.
- Enforce overlapping time-interval constraints at the database level or an equivalently robust transactional mechanism; frontend checks alone are insufficient. Handle simultaneous requests, partial overlaps and boundary times.
- Practical, trial, simulator, theory and RTO test-day bookings must use appropriate resource and capacity rules.
- Notify users of booking confirmation, changes and day-before reminders.
- Never expose other learners’ identities in student-facing availability.

### Credit and cancellation rules

- Completion consumes the applicable credit once; repeated/retried actions must be idempotent.
- Student cancellation less than three hours before the lesson consumes one credit; exactly three hours is not late under the brief’s wording.
- Provide clear warnings before cancellation, show resulting balance and preserve the reason and transaction history.
- School-initiated cancellations should preserve student credits under the proposed policy. Define configurable no-show, trial, refund and adjustment behaviour rather than assuming the brief specifies it.
- Offer paid additional lessons when credits run out. Avoid negative balances or double consumption. Preserve credit history and allow authorized audited corrections.

## 9. Rush-hour and capacity management

Solve the general peak-demand problem, not a hardcoded 7 AM example.

- Calculate capacity from compatible instructor–vehicle–time combinations and other applicable resources.
- Display requests, confirmed allocations, remaining capacity, demand by time period, utilization and unresolved demand.
- Maintain a waiting list for unavailable preferred slots; define a fair, documented allocation policy and avoid duplicate offers or reservations.
- Suggest valid alternative slots/instructors while respecting student preferences and course rules.
- Notify eligible waiting learners when slots become available; revalidate availability at acceptance.
- Support bulk reassignment when an instructor is absent or a vehicle becomes unavailable. Provide an actionable operations queue for unresolved bookings.
- Handle any number of requests, instructors and vehicles within deployment capacity. Example: 15 requests for eight compatible allocations should not create 15 confirmations; allocate at most eight and offer alternatives to the rest.

Waiting lists and capacity analytics are engineering extensions of the original peak-demand scene, not explicit prescribed algorithms.

## 10. Transportation, pickup/drop-off and route management

- Managers/staff configure named routes, start/end points, waypoints, supported vehicle types, estimated duration, difficulty and valid pickup/drop-off locations.
- Students select or reuse saved pickup/drop-off details during booking; instructors see the resulting route and transportation instructions.
- Use coordinates or validated address/location records; enable location capture or a lightweight selection interface where feasible.
- Generate shareable Google Maps directions URLs with origin, destination and supported waypoints. Provide a compact route card/widget with route summary, open and copy/share actions.
- **No embedded live Google Maps rendering or self-hosted routing engine.** Google Maps links are the agreed lightweight route experience; the core flow must not require a paid Google Maps API.
- Optimize route choice and pickup/drop-off ordering using available locations, compatible routes, time windows and reasonable deterministic heuristics. Respect actual booking duration and avoid promising impossible allocations.
- Provide journey states and optional live GPS updates from the instructor’s device when permission, connectivity and browser support allow. Scope access to the relevant active booking; stop tracking at completion/cancellation and avoid unnecessary location retention.
- Show a pickup ETA only when grounded in current location and a defensible estimate. Label approximate/stale estimates and use status-only updates when ETA is unavailable. Do not fabricate tracking data or rely on background browser GPS working universally.

## 11. Lesson management and attendance

Support a complete lifecycle: requested → confirmed → en route (where applicable) → arrived → in progress → completed → assessment recorded. Also handle rejected, cancelled, rescheduled, no-show, disputed and corrected attendance states.

- Record scheduled and actual times, instructor, vehicle, student, lesson type, attendance, feedback, skills practised and credit consumption.
- Record actual teaching duration for payroll and vehicle usage history; do not equate every scheduled lesson with delivered teaching.
- Allow authorized correction with audit trail; retain the original record and avoid duplicate financial or credit effects.
- Students can view next/past lessons, remaining balance, feedback and booking status.
- Allow ratings only for completed lessons by the relevant student; preserve rating context for manager review.

## 12. Practical learning, assessment and progress

- Define configurable skill sets per course/vehicle category, e.g. steering, mirrors, clutch, braking, gears, reverse parking, hill start and traffic awareness.
- Instructors record session-specific skill assessments, proficiency, notes, weaknesses and recommendations on their phones.
- Authorized instructors can quickly see previous learning history when taking over a student. Keep student progress independent of instructor assignment.
- Display progress to students and authorized parents; allow managers to review learning outcomes without exposing unnecessary private data.
- Track lesson completion, practical skill mastery, theory preparation, driving-test readiness and licence status as separate but connected indicators.
- Support repeated practice, different curricula, additional lessons and students who exhaust credits before mastering the required skills.
- Readiness must reflect defined criteria and actual assessment data, not a fabricated percentage or lesson completion alone.

## 13. Learning resource management

Provide a dedicated learning centre integrated with courses, students and practical lessons.

- Upload, categorize, preview and download PDFs and permitted local materials; store files securely on persistent server storage.
- Add YouTube links and optional locally hosted videos, instructor notes, theory materials, road-sign content, practical checklists, quizzes and mock examinations.
- Assign resources to individual learners, groups, courses or sessions. Track assignment date, optional deadline, completion and history.
- Provide an efficient assignment interface and a student view that prioritizes pending/recommended materials.
- YouTube links are optional external content; the learning centre and quizzes must function without YouTube connectivity. Do not claim verified viewing completion from a simple link click; support honest student-marked completion.
- Validate upload size/type, authorize access and prevent unsafe file serving.

## 14. Dynamic quizzes and mock examinations

- Maintain a configurable, validated question bank for road signs, traffic rules and safe driving, with accurate visual assets and explanations.
- Staff can create/edit/deactivate/categorize questions and import a question bank where supported.
- Support randomized questions and answer order, topic-specific practice, timed learner’s licence mock tests, scoring and result explanations.
- Preserve attempt history, scores and the question version used for each attempt. Handle retries and interrupted tests consistently.
- Show instructors and staff examination readiness from actual scores and recent attempts.
- Keep quiz enhancements practical; no adaptive difficulty engine or AI-generated courses/questions are required. Do not describe practice scores as official RTO results.

## 15. RTO and licence lifecycle

Support learners with no licence, an existing learner’s licence, or an existing driving licence (e.g. refresher). Handle separate applicable vehicle categories and repeated applications/attempts.

### End-to-end workflow

1. Collect and verify documents; reuse the learner’s existing profile and documents.
2. Prepare learner’s licence application information and validate missing requirements.
3. Redirect authorized users to the official Sarathi/Parivahan portal where external submission is necessary; store genuine application references and acknowledgements.
4. Record learner’s licence test appointments, results and actual issuance/validity dates in a separate RTO calendar.
5. Enable regular practical lessons only after applicable licence eligibility is verified; handle trials and already-licensed refreshers under their own eligibility rules.
6. Track the brief’s minimum 30-day wait and six-month learner’s licence validity, generate expiry reminders and prevent ineligible driving-test scheduling.
7. Prepare the driving licence application using verified details, assessments and documents; record the official application reference and appointment.
8. Reserve the vehicle used during training for test day wherever possible, using the same scheduling constraints as other reservations.
9. Record test result and each attempt. After failure, arrange additional practice and a new eligible test date. Preserve previous results.
10. After passing, track licence issuance, ask for a review and offer relevant further courses.

- Handle expired/rejected documents, appointment postponement/cancellation, expired learner’s licences, failed attempts, vehicle breakdowns and issuance pending after passing.
- Show status, blockers, next actions, appointments and responsible staff on both student and office dashboards.
- Record government fees separately from school service fees.
- Direct government API submission is not assumed available. Use a modular authorized integration adapter if a legitimate permitted integration is established. Do not bypass OTPs, CAPTCHAs or authentication, and never fabricate official application references.

## 16. Fleet management

Maintain a dynamic vehicle registry rather than hardcoding 12 cars and six scooters.

- Store registration number, category, model, dual-control suitability where applicable, status, odometer, documents, availability and history.
- Manage registration certificates, insurance, pollution/fitness certificates where applicable, service history and configurable document types.
- Track expiry/renewal dates, scheduled maintenance and preventive reminders.
- Block vehicles from relevant bookings when unavailable, unsafe or missing required valid documentation.
- Track historical vehicle use, assigned and actual drivers, lesson/test reservations, expenses, repairs and downtime.
- Allow vehicle onboarding, deactivation and safe return-to-service with historical records intact.

## 17. Fuel, maintenance and vehicle expenses

Every vehicle has an expense ledger linked to relevant incidents, maintenance and payments.

| Expense type | Information |
|---|---|
| Fuel | Date, litres, unit price, total, odometer, receipt/reference |
| Scheduled maintenance | Service type, date, parts, labour, cost, next service due |
| Repairs | Breakdown/incident, work performed, costs, downtime |
| Insurance | Premium, renewal date, policy/document |
| Traffic fines | Amount, liability/confirmed driver, payment status |
| Other | Configurable category, amount, date and notes |

- Staff can record expenses quickly from phone or desktop, correct errors with audit history and attach receipts where appropriate.
- Report costs by vehicle, period and category; calculate cost per lesson and cost per kilometre only when underlying usage data supports it.
- Report vehicle profitability only where revenue attribution is defined and supported. Avoid invented mileage or allocations.
- Link maintenance expenses to maintenance records and prevent double-counting in reports.

## 18. Breakdown, absence and emergency management

A reported breakdown must initiate a complete disruption workflow:

1. Record incident, affected vehicle, time, severity and reporting user.
2. Block future/incompatible use of that vehicle and identify affected lesson and test reservations.
3. Alert the responsible staff/manager and instructor immediately through available channels.
4. Find compatible replacement resources using the central scheduling engine.
5. Reassign atomically if possible; otherwise propose rescheduling/cancellation with preserved student credits according to policy.
6. Notify affected learners and instructors of actual changes; keep unresolved cases in an operations queue.
7. Record repair/service, cost, downtime and return-to-service authorization.

Apply the same generic disruption logic to instructor sickness, unexpected leave, simulator outages and other resource unavailability. Allow managers to review and resolve multiple affected bookings in a single workspace. Do not special-case “Car 7” or a particular time.

## 19. Traffic fine management

- Record vehicle, violation date/time, type, amount, evidence/reference, status, payment and responsible driver when confirmed.
- Search historical actual vehicle usage and lesson records to identify candidate drivers.
- Allow staff to investigate ambiguous cases and record confirmed responsibility; do not automatically blame a scheduled student without evidence of who was actually driving.
- Preserve fine history, financial impact, resolution and audit trail.

## 20. Billing, payments and accounting

Support course fees, extra lessons, refresher lessons, licence services and government fees.

- Use invoices, itemized invoice lines, payment transactions, allocations and adjustments rather than a paid/unpaid flag.
- Support cash, card and UPI payment recording (manual recording is sufficient without a payment gateway), partial payments, instalments, outstanding balances, due dates and payer identity.
- Allow deposits at joining and remaining payment before the test; support other configurable instalment arrangements.
- Produce clear downloadable GST invoices and receipts, showing government licence fees separately from school charges. Configure appropriate tax treatment rather than applying one arbitrary rate to all items.
- Support discounts, refunds, cancellation/credit adjustments and audited corrections; preserve original transaction history and purchased course pricing.
- Make duplicate payment recording and repeated requests safe; use precise monetary arithmetic and transactional updates.
- Provide student/authorized payer billing history and staff collection workflows. Keep outstanding balance calculation consistent with invoices, payments and adjustments.
- Define whether each owner report uses cash collections or another accounting basis; label it clearly and avoid double counting.

## 21. Instructor and staff management; payroll

- Onboard instructors and staff; manage qualifications, permissions, supported vehicle categories, shifts, leave, availability and compensation rates.
- Assign learners and sessions through shared scheduling services and maintain assignment history.
- Track instructor utilization, completed teaching, punctuality, student progress, ratings and feedback in context.
- Calculate payroll from actual eligible teaching duration and applicable rates, preserving historical rates and payroll periods.
- Track adjustments, amount due, payment status and payroll history. Do not pay cancelled or unattended lessons as if they were taught unless an explicit compensation policy provides for it.
- Support deactivation without destroying historical lesson, assessment, payroll or audit records.

## 22. Notification and communication engine

Centralize notification events, scheduled reminders, recipient rules, preferences, delivery attempts, read state and duplicate prevention.

| Event | Typical recipients |
|---|---|
| Booking requested/confirmed/proposed | Relevant student, instructor and staff |
| Next-day lesson reminder | Student/instructor as configured |
| Slot becomes available | Eligible waiting students |
| Reschedule or cancellation | Affected users |
| En route, pickup approaching or arrived | Relevant student |
| Vehicle breakdown or instructor absence | Responsible manager/staff and affected users |
| Learner’s licence expiry or RTO appointment | Student and responsible staff |
| Vehicle maintenance/insurance due | Manager/staff |
| Payment due | Student or authorized payer |
| Learning resource assigned | Student |
| Course or test completed | Student; review/further-course follow-up where appropriate |

- In-app notifications must work without external services. Use a reliable scheduled worker and persistent event/outbox mechanism or equivalent; avoid duplicate reminders on retries/restarts.
- Optional WhatsApp integration: booking updates, slot openings, reminders, pickup status/ETA and other consented messages. Support prefilled manual WhatsApp links if automated delivery is unavailable or not permitted.
- Use an approved provider only where permitted, record actual delivery status and never mark undelivered messages as sent. Respect consent and protect sensitive information.
- Optional push notifications must gracefully fall back to in-app delivery. Do not assume all installed web apps support the same background capabilities.

## 23. AI calling and audio redirection

The voice assistant is an enhancement over existing FirstGear services, not a separate booking or identity system.

### Inbound and outbound workflows

- Handle course enquiries, prices, available slots, booking/rescheduling requests, upcoming lessons, permitted application status and staff callback requests.
- Allow authorized instructors/staff to initiate or schedule confirmation, availability, rescheduling, reminder and enquiry-follow-up calls.
- Verify identity before disclosing private records or making changes. Confirm the intended action and run the same scheduling, permission, eligibility and financial rules as the web app.
- Record call outcome, booking reference and failures; provide manual handoff/callback and transparent fallback.
- Implement agreed audio redirection/handoff between the application and calling module; define transport, connection states, errors, permissions and cleanup. Coordinate audio and call logic as distinct responsibilities.
- Keep local/browser voice or internal calling possible if public telephone integrations are not approved. Public phone calls need legitimate telephony connectivity; do not simulate a public call and present it as real.
- Treat the AI/voice service as optional; failures must not break enrolment, booking or other core operations.

## 24. Owner reporting and business intelligence

All metrics are calculated from actual operational, financial and historical records. Support today, this week, this month and custom date filters, plus CSV/PDF exports suitable for sharing.

| Metric | Basis |
|---|---|
| Revenue by course/source | Defined collections or recognized revenue associated with enrolments/services |
| Outstanding balances | Invoice amounts less allocated payments and adjustments |
| Fuel/maintenance/operating costs | Recorded expenses by vehicle, category and period |
| Payroll | Eligible actual teaching duration × applicable rate, with adjustments |
| First-attempt pass rate | First-attempt passes / learners with recorded first-attempt outcomes for the defined cohort |
| Enquiry conversion | Converted unique enquiries / eligible unique enquiries in a defined cohort |
| Trial conversion | Converted trial learners / eligible trial learners |
| Vehicle reliability | Breakdown frequency, downtime and repair history |
| Utilization and rush-hour demand | Actual booked/taught capacity, requests and unresolved demand |
| Cancellation and completion rates | Booking outcome records |
| Profitability | Documented revenue and expense basis; only attribute where supported |

Clearly label metric definitions, filters, empty datasets and missing inputs. Avoid hardcoded totals, fabricated growth rates, divide-by-zero errors and duplicate counting across modules.

## 25. Role-specific dashboards and workspaces

| Role | Primary workspace |
|---|---|
| Student | Next lesson, quick booking, progress, assigned resources, quizzes, payments, licence journey, notifications |
| Parent | Authorized learner’s progress, upcoming sessions, results and appropriate billing information |
| Instructor | Today’s timetable, booking requests, student history, quick attendance/assessment, journey controls and communication |
| Technical staff | Enquiry/registration queue, document verification, timetable, RTO calendar, pending actions |
| Manager | Daily operations, rush-hour capacity, incidents, fleet, staff, walk-in admissions, expenses and scheduling |
| Owner | Revenue, expenses, outstanding balances, payroll, conversion/pass rates, vehicle performance and exports |

Each dashboard must surface actions requiring attention, not merely decorative statistics. All actions must connect to existing business services. Mobile and desktop users must have access to the full set of functions appropriate to their role.

## 26. Technical architecture and foundations

Use a modular monolith: React web/PWA frontend → FastAPI REST/WebSocket backend → PostgreSQL and protected persistent storage. Run locally and deploy to the agreed VPS or supported deployment environment using Docker Compose. Existing stack is React, Tailwind, FastAPI and PostgreSQL; reuse sound implementation rather than introducing a new framework without justification.

| Foundation | Requirement |
|---|---|
| Frontend | React, Tailwind, responsive reusable components, PWA manifest and service worker |
| Backend | FastAPI with clear modules, shared services and documented API contracts |
| Database | PostgreSQL, relational constraints, appropriate indexes and transactions |
| ORM/migrations | SQLAlchemy and Alembic; data-preserving migration path |
| Auth | Secure password hashing, session/token handling and server-side authorization |
| Storage | Protected persistent document/resource volumes, authorized downloads and backups |
| Background work | Persistent reminders, expiry checks, notifications and safe retry behaviour |
| Realtime | WebSockets or suitable polling for relevant updates; graceful disconnect recovery |
| Deployment | Docker Compose, production frontend serving/reverse proxy, HTTPS and health checks |
| Security | Input validation, least privilege, audit trail, secrets management and appropriate rate limits |
| Operations | Structured logs, health checks, backup/restore procedures and clear local setup |
| Integrations | Optional adapters for voice, WhatsApp, maps/links and authorized RTO access |

### Core data model (conceptual, not a prescribed physical schema)

- Identity: people, accounts, roles/permissions, student profiles, parent links, staff/instructor profiles.
- CRM/admissions: enquiries, follow-ups, trials, documents, verification history, signatures.
- Courses: templates/versions, enrolments, curricula, lesson types, credits and credit transactions.
- Scheduling: shifts, availability blocks, resources, bookings, reservations, waitlist, changes, attendance and usage logs.
- Transport: saved locations, routes/waypoints, pickup/drop-off details and journey events.
- Learning: skills, session assessments, resources, assignments, question bank, examinations and attempts.
- Licensing: category-specific licence records, applications, appointments, attempts and results.
- Fleet: vehicles, papers, maintenance, incidents, fuel/expenses and fines.
- Finance: invoices, lines, payments, allocations, refunds, payroll and adjustments.
- Communication: notifications, scheduled jobs, delivery attempts, calls and outcome records.
- Audit/configuration: event history, school settings, policy versions and reference data.

Use stable identifiers, appropriate foreign keys, uniqueness constraints, timestamps, history and state transitions. Preserve existing data through migrations and provide safe seed/demo data. Use a separate development database/Compose project for the V2 branch; do not modify the working submission’s production data inadvertently.

### Scalability and correctness rules

- Course definitions, resource counts, durations, pricing, operating hours and policies must be configurable. Seed data is not a limit.
- Generate availability from current records, not prewritten example slots. Prevent conflicting allocations under concurrent requests.
- Separate booking states, credit transactions, skills, registration and licence states; avoid a single overloaded status or counter.
- All operations enforce role and object-level permissions, validation and legal/business prerequisites on the server.
- Use idempotency/transactional semantics for booking confirmations, credit consumption, payments, notifications and retried operations.
- Maintain history rather than deleting records referenced by past transactions; support deactivation and audited corrections.
- Use pagination, filtering, indexes and bounded queries for growing datasets. Avoid loading all students/vehicles/bookings in one request.
- Keep analytics derived from transactions; define consistent time zones, date boundaries and monetary calculations. Use the school’s configured local time for user-facing schedules, and timezone-aware timestamps internally.
- Core features must survive unavailable external providers and network interruptions with explicit states. Do not confirm server-side actions until committed.
- Never add placeholders, dead buttons, fake statistics, unverified integrations or demo-only branches to satisfy a scenario.
- Document business rules and tests so team members can explain and maintain their code.

## 27. End-to-end acceptance and regression checklist

The following must be tested against persistent data, with realistic non-example variations. Mark complete only after successful verification; this document does not assert that any test has already passed.

### Admission, access and courses

- [ ] Manager enrols a walk-in student without an existing login account; the student can activate their account later.
- [ ] Parent enrols and pays for a child; authorized parent access works without exposing unrelated records.
- [ ] Trial converts into enrolment without duplicate profile/document entry; multiple enquiries are handled safely.
- [ ] Returning learner purchases a new course using existing verified records.
- [ ] Manager creates a new course with a different duration, price, lesson count and curriculum; no code change is required.
- [ ] Student enrols in two categories; independent credits and licence paths are preserved.
- [ ] Existing purchased package terms remain unchanged when catalogue prices change.
- [ ] Unauthorized role or unrelated student/parent cannot access private records, files or mutations.

### Scheduling, rush-hour and lessons

- [ ] Two simultaneous requests for overlapping instructor/vehicle resources cannot both confirm.
- [ ] Different-duration and partially overlapping sessions are handled correctly; adjacent valid sessions can be booked.
- [ ] Student with multiple courses cannot reserve overlapping sessions for themselves.
- [ ] Fifteen requests for eight compatible allocations produce no overbooking; remaining requests get waitlist/alternative handling.
- [ ] A cancellation creates a valid slot offer for eligible waiting students without double allocation.
- [ ] Rescheduling is atomic; a failed replacement reservation preserves the original booking.
- [ ] Instructor absence identifies affected bookings and supports validated reassignment or rescheduling.
- [ ] Late cancellation consumes exactly one credit; exactly three hours is not late; school cancellation preserves credit under the agreed policy.
- [ ] Repeated completion requests do not deduct credits twice; actual attendance/teaching duration is recorded.
- [ ] Student exhausts credits without mastery and can purchase extra lessons.
- [ ] Simulator, theory and test-day reservations use appropriate resource rules.

### Learning, routes and licensing

- [ ] A new instructor can see relevant prior assessments and continue the learner’s training.
- [ ] Staff assigns a PDF, YouTube link and quiz; the student can access and track them on a phone.
- [ ] Multiple quiz attempts preserve scores, explanations and question history.
- [ ] Pickup/drop-off choices persist; generated Google Maps route links reflect the actual booking.
- [ ] Journey status and optional tracking respect permission, booking scope and disconnect handling; stale ETA is not presented as live.
- [ ] Student with an existing valid learner’s/driving licence takes the correct applicable path.
- [ ] Expiry reminder fires and ineligible practical/test bookings are blocked where applicable.
- [ ] RTO wait and validity rules are enforced using actual issue/expiry dates; multiple categories/attempts work.
- [ ] Failed test leads to additional training and rebooking while retaining all previous results.
- [ ] Preferred test vehicle becomes unavailable and staff can resolve the reservation.
- [ ] Passed test leads to issuance tracking, review request and next-course offer.

### Fleet, finance and reporting

- [ ] Vehicle breakdown before pickup blocks the vehicle, identifies affected lessons, triggers notifications and allows safe reassignment.
- [ ] Multiple affected bookings can be resolved without creating conflicts; unresolved cases remain visible.
- [ ] Maintenance/insurance expiry reminders and resource blocking work on any applicable vehicle.
- [ ] Staff records fuel and maintenance expenses; per-vehicle and period totals reconcile with transactions.
- [ ] A traffic fine identifies candidate drivers from historical usage and supports investigated confirmation.
- [ ] Multiple partial payments and audited adjustments produce correct outstanding balances and receipts.
- [ ] GST invoice distinguishes school charges from government fees with configured tax treatment.
- [ ] Instructor payroll uses actual eligible teaching hours and historical rates.
- [ ] Owner generates daily, weekly, monthly and custom-date reports/exports that reconcile with underlying records.
- [ ] Duplicate/retried payment, credit and notification operations do not create duplicate effects.

### Mobile/PWA, UX, integration and deployment

- [ ] Every role can complete core workflows on a phone and in a desktop browser.
- [ ] App can be added to the iOS/Android home screen on supported browsers and launches with correct role/session handling.
- [ ] Manifest, icons, HTTPS and service worker work; offline/reconnect/update states are honest and usable.
- [ ] No sensitive private data is exposed by client cache or a previous user’s session.
- [ ] Mobile screens have no unintended horizontal scroll, unusable small controls or inaccessible actions.
- [ ] Frequent workflows meet the 2–3 interaction target; ordinary workflows meet the maximum 5 interaction target on mobile and desktop, with necessary exceptions documented.
- [ ] WhatsApp/voice features use the same underlying business services; failed/unavailable providers have working manual or in-app fallbacks.
- [ ] Core system runs without optional third-party APIs and does not misrepresent simulated functionality as real integration.
- [ ] Clean setup, migrations, health checks and demo data work locally; deployed application is usable from a phone and desktop over HTTPS.
- [ ] Restarting containers preserves database records and uploaded files; backup and restore procedure is documented/tested.

## 28. Implementation order for V2 consolidation

1. Audit the existing repository against this specification; classify requirements as working, partial, broken or missing. Preserve the stable main branch and isolate V2 data/configuration.
2. Establish data model, migrations, authentication, permissions, shared service contracts, core design system and mobile/PWA skeleton.
3. Build or repair enquiry CRM, walk-in admission, reusable student records, documents, signatures and course/enrolment engine.
4. Build or repair central scheduling, booking state machine, credit ledger, concurrency protection, rush-hour handling and capacity dashboard.
5. Integrate staff/instructor operations, fleet, fuel/maintenance expenses, incident reassignment and transportation/route links.
6. Integrate learning resources, skill assessments, progress, parent access and quiz improvements.
7. Integrate RTO applications, eligibility, calendar, expiry, test attempts and post-course workflows.
8. Integrate invoices, payments, expenses, payroll, reporting and exports.
9. Complete notifications, optional voice/audio handoff, WhatsApp and any permitted tracking/ETA enhancements.
10. Polish all mobile and desktop journeys continuously; run the complete acceptance suite, interaction-count checks and deployment verification before merging or submitting.

Build vertical slices and test across roles after every phase rather than building disconnected modules. Do not postpone UX until the end; the design system and interaction budget apply throughout development.

## 29. Explicit exclusions, constraints and decisions to confirm

- Excluded: AI-generated courses, adaptive quiz difficulty, self-hosted routing engines, embedded live Google Maps rendering and unnecessary native app/microservice rewrites.
- Google Maps route links are included; direct map SDK/API usage is not assumed. Optional live GPS/ETA is conditional on permissions and reliable supported data.
- WhatsApp automated messaging and public telephone AI calls depend on permitted external integrations and credentials. Keep manual/in-app/browser alternatives. Confirm the organizers’ external API rules before enabling providers.
- RTO application preparation, manual status/reference tracking and official portal redirection are included. Direct automated official submissions require authorized integration; no such API is assumed available.
- Booking acceptance versus auto-confirmation, waitlist ordering, no-show/adjustment policies, tax treatment, readiness thresholds and payroll compensation exceptions require documented school configuration or team agreement. Do not silently invent mandatory legal rules.
- Two-to-five-click targets refer to ordinary application interactions, not the number of required form fields, statutory external-portal actions or security confirmations.
- This is a target product specification, not a verified audit of the current repository. All implementation claims must be confirmed by inspecting and testing the actual code.

## 30. Requirements traceability to the original brief

| Original brief section | Coverage in this specification |
|---|---|
| Pages 1–2: Challenge, school, courses and current pain points | §§1–8, 24–26 |
| Page 3: A nervous beginner calls | §§4–7 |
| Page 3: The 7 AM rush | §§8–11, 18, 22 |
| Page 4: Clutch, brake and the hill start | §§11–14, 25 |
| Page 4: From learner’s licence to test day | §§15, 18, 22 |
| Page 4: Car 7 won’t start | §§16–19, 22, 24 |
| Page 5: The owner, at the end of the month | §§17, 20–24 |
| Agreed product extensions | §§2–3, 9–10, 13–14, 22–23, 27–29 |

The original brief establishes the business problems, course examples and explicit operational rules. The mobile-first PWA, interaction budget, waiting list, route links, detailed ledgers, AI calling and WhatsApp are our additional implementation/product requirements or agreed engineering extensions.

---

**Definition of done:** FirstGear is a genuinely usable mobile-first and desktop ERP whose core workflows run end to end on persistent data, remain correct under concurrent and unexpected operations, require minimal user effort, preserve history and permissions, and do not depend on unapproved external services. Every feature must be connected to the shared foundations and verifiable through realistic tests—not merely a demonstration tailored to the examples in the brief.
