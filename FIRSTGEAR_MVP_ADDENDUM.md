## Additional mandatory MVP requirements

### Student lifecycle and registration

Implement an end-to-end student lifecycle management system, beginning with signup and ending with driving licence issuance.

Maintain explicit registration and application statuses. Display a visual progress tracker on the student dashboard showing completed stages, the current stage, pending requirements and upcoming appointments.

Allow authorized staff to collect, verify and reuse student information and documents throughout the entire lifecycle without requiring repeated data entry.

### Learning resource management

Provide a dedicated learning centre where authorized instructors, managers and technical staff can create and assign the following resources.

- YouTube videos and learning materials.
- Theory lessons.
- Road-sign quizzes.
- Practice examinations.
- Learner’s licence mock tests.

Track resource completion, examination attempts, scores and preparation progress. Allow resources to be assigned to individual students or entire courses.

### RTO application management

Provide an internal interface for authorized staff to prepare and manage learner’s licence and driving licence applications using existing verified student information.

Implement a modular RTO integration layer that can support future external integrations. For the MVP, support application preparation, document validation, manual submission tracking, external reference numbers, appointment scheduling and result recording.

Keep the external integration replaceable and independent of the core application.

### Practical training eligibility

Unlock regular practical driving sessions only after the student’s learner’s licence has been verified. Trial lessons must follow a separate eligibility workflow.

Validate eligibility before confirming practical training bookings.

### Route and transportation management

Allow managers and technical staff to create predefined training routes with configurable pickup points, drop-off points, estimated durations and supported vehicle categories.

During session booking, allow students to select the following details.

- Available time slot.
- Preferred instructor.
- Pickup location.
- Drop-off location.
- Available predefined training route.

Display these details on the instructor’s timetable and lesson dashboard.

### Continuous learning and driving readiness

Maintain a persistent student learning record across sessions and instructors.

Instructors must be able to review previous assessments, identify weaknesses, update skill mastery, record feedback and indicate driving test readiness.

Keep practical skills, lesson credits, theory performance and licence application progress as separate but connected indicators.

### Driving test preparation

Once a student meets the necessary eligibility requirements, allow authorized staff to initiate driving test preparation using existing documents, learner’s licence information and instructor assessments.

Track application status, pending requirements, test appointments, assigned test vehicles, results and subsequent attempts.

### Scalability and API-first architecture

Design the system to comfortably support driving schools enrolling at least 120 new students per month, multiple instructors, simultaneous bookings and growing historical records.

Use FastAPI as the central business logic and API layer, PostgreSQL as the persistent database, and React as the frontend.

Use reusable, documented APIs, database transactions, appropriate indexes, pagination, role-based access control and audit logging.

Minimize mandatory third-party dependencies. External services such as telephony, notifications, maps and RTO integrations must be modular and replaceable. Core workflows must remain functional without them.
