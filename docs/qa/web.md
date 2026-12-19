# Browser and integration audit

Baseline used a disposable seeded Docker Compose project with Chromium in Asia/Kolkata. The shared demo was excluded. Test commands are in frontend/tests.

- W1. Of 103 role and route combinations at four widths, 61 reported accessibility violations. All combinations rendered without document overflow, unexpected redirects or HTTP failures. The shared navigation labels failed colour contrast. The exam editor and manual notification form lacked accessible select names. The initial axe scan covered four roles. Width and navigation checks covered all six.
- W2. In two signed-in tabs, logging out from Account left the other tab displaying identifiable billing records after three seconds. Protected deep links, cache contents, actual offline navigation and reconnection passed.
- W3. Reviewing the scheduling form showed that moving a booking performs new-lesson eligibility checks even when a credit is already reserved. Changes to route, kind and category were discarded by the move request.
- W4. Reports use UTC calendar boundaries while billing uses India time. The same payment can fall on different business dates.
- W5. A browser move request reproduced W3 against generic availability. Exiting and entering the new lesson form also preserves stale slot state by inspection.
- A Compose backup and restore into empty volumes preserved the one ₹7,500 invoice, three bookings and a test upload. Both archive checksums passed.
- Integration pre-fix run of study and alerts tests found five failures and four expected failures. These cover interrupted quiz review, course assignment notifications, expiry and appointment recipients, licence issue validation, callback retries and special reminders. See the domain logs for details.
