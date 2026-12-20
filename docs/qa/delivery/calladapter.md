# AI calling adapter delivery

## Bolna

Set `AUTOMATION_CALLS_ENABLED=true`, `AUTOMATION_CALL_PROVIDER=bolna`, `BOLNA_API_KEY`, `BOLNA_AGENT_ID` and `BOLNA_FROM_PHONE_NUMBER` (international format). Set `BOLNA_TEST_RECIPIENT` to the international-format number of the single consenting pilot learner. Deploy with the automation worker running. Configure the learner's auto-booking policy in **Operations → Auto-booking**, then opt in to automatic booking and confirmation calls as that learner.

In the Bolna agent prompt, read `{{lesson_start_ist}}` and `{{pickup}}` as booking data. Introduce yourself as FirstGear's AI assistant. Ask the learner to confirm the stated lesson or request a staff callback. A request for another time also goes to staff. Say that FirstGear will process their response after the call. Never promise a booking change over the phone.

Configure a Bolna predefined extraction named **Lesson outcome** in the **FirstGear Booking** category. Use the values `confirm` for an explicit agreement to the stated lesson, `reschedule` for a request to change it, and `human` for a callback, missing agreement, a wrong number, or uncertainty. FirstGear reads the authenticated execution record after Bolna completes processing. Only a non-voicemail `confirm` with confidence at least 0.9 can confirm a still-provisional booking. The worker uses the existing staff fallback for other final outcomes. It stores the execution ID and booking outcome, without saving the call transcript or recording. An uncertain call submission goes to staff instead of redialling.

## Generic gateway

AI calling defaults to disabled. To opt in, set `AUTOMATION_CALLS_ENABLED=true`, `AUTOMATION_CALL_PROVIDER_URL` to the HTTPS endpoint (port 443, no user info, query or fragment), and `AUTOMATION_CALL_PROVIDER_TOKEN` to a bearer credential in the process environment. Never commit credentials. Configure `AUTOMATION_WEBHOOK_SECRET` separately for the existing signed outcome endpoint. A disabled or invalid configuration creates an in-app prompt and, if the student has consented to calls, a staff callback task. Students without both automation opt-in and call consent are never sent to the provider. Phone numbers must be E.164.

The gateway must accept POST JSON with `call_id`, `to`, `lesson_start_ist`, `pickup`, `available_slots_ist`, and `instructions`, and return HTTP 200, 201 or 202 with JSON `{"id":"provider-reference"}`. It must enforce the `Idempotency-Key` header across retries, including uncertain network failures, and treat an existing key as the same call even if availability subsequently changes. It must identify the AI assistant, follow the supplied instructions, avoid inventing slots and not claim success before FirstGear accepts the outcome. Data sent is limited to the destination, call ID, lesson time, pickup, and availability; no names, student IDs, credentials in URLs, or transcripts are sent. The client rejects redirects, limits response bytes to 16 KiB, uses a five-second socket timeout and stores generic provider errors. A socket timeout is not a strict total wall-clock deadline.

The gateway integration must send outcomes to the existing `POST /automation/calls/{call_id}/outcome` endpoint, signing the exact JSON bytes with HMAC SHA-256 in `X-Automation-Signature: sha256=<hex>` using `AUTOMATION_WEBHOOK_SECRET`. Supply a unique `event_id` and outcome `confirm`, `reschedule` (with timezone-aware `start_at` and `end_at`), or `human`. The existing endpoint deduplicates events and rescheduling revalidates scheduling constraints. The gateway must use the latest supplied slots and communicate failure when a slot is no longer available. No endpoint URL or webhook secret is transmitted to the gateway in the call request; configure them separately on the gateway.

## Limitations and release checks

- This defines a generic gateway contract; no real provider integration, calling behavior, webhook signing, idempotency enforcement, or voice prompts have been verified against a live provider. Test with a contracted gateway before enabling.
- Offered slots are a point-in-time snapshot, not a reservation. The existing callback accepts any otherwise valid reschedule, and does not enforce membership in the originally offered snapshot; the gateway must enforce that policy. The existing callback also does not verify that the associated call is currently placed. Hardening those checks requires changes outside the assigned `_place` scope and durable offer storage.
- A lost response followed by a retry uses the same idempotency key, but the offer snapshot may differ. Correct deduplication depends on the gateway contract. Calls can remain in flight when consent is later withdrawn; cancellation of already accepted calls is not implemented.
- The call instructions depend on the external assistant following them; untrusted pickup text should be treated as data by the gateway. Review privacy, provider retention, and consent before enabling.
- The request contained both “No migrations” and a request for `v3_calladapter` off `v2_assurance`; no migration was created because this change requires no schema and the instructions conflict. The existing automation router and outcome endpoint are reused.
- Tests use mocked HTTP and SQLite only; no external network or database is needed.

## Verification

`../.venv/bin/python -m pytest -q tests/test_calladapter.py tests/test_automation.py -k 'calladapter or call_retries or opt_out or tick_with_expiring'` from `backend`: **10 passed, 11 deselected**. The tests use an in-memory SQLite database and mock the HTTP opener. A broader run of both files was interrupted after 13 tests completed without failures because it stalled; it is not claimed as passing.
