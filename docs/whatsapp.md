# WhatsApp Business integration

FirstGear talks to the **WhatsApp Business Cloud API** (Meta Graph API) directly. It's off unless configured, and every send respects the learner's **Allow WhatsApp contact** preference.

## What it does

| Direction | Behaviour | Code |
| --- | --- | --- |
| Outbound notifications | Lesson booked/cancelled/rescheduled/reminder, instructor change, RTO test appointment, payment reminder, callback and document review notifications are also sent on WhatsApp to learners who opted in. Delivery is queued, retried with back-off (up to five attempts) and recorded per attempt. | `backend/app/integrations/whatsapp.py`, `backend/app/modules/notifications/service.py` |
| Staff messages | Office staff can message a consenting learner from **Calls**, or reply to a WhatsApp enquiry from its history. | `POST /api/v1/integrations/whatsapp/messages`, `frontend/src/app/WhatsAppSend.jsx` |
| Inbound messages | Every message to the business number becomes an enquiry (source WhatsApp). A repeat sender is added to their open enquiry's history instead of creating a duplicate, and Meta retries are ignored. | `POST /api/v1/integrations/whatsapp/webhook` |
| Delivery receipts | Meta's `sent` / `delivered` / `read` / `failed` statuses are appended to the delivery history. | same webhook |
| Opt-out | A learner replying **STOP** or **UNSUBSCRIBE** has WhatsApp consent withdrawn. | same webhook |

Instructors, students and parents can't use the send endpoint or status endpoint.

## Setup

1. In [Meta for Developers](https://developers.facebook.com/), create an app, add **WhatsApp**, and register the business phone number.
2. Create a **permanent system-user access token** with `whatsapp_business_messaging` permission. The temporary dashboard token expires within a day.
3. Optional but recommended: create and get approval for a **Utility** template, e.g. `firstgear_update` with the body `{{1}}: {{2}}`. FirstGear passes the notification title as `{{1}}` and the body as `{{2}}`. Without a template, only free-form text is sent, which WhatsApp delivers only within 24 hours of the learner last messaging you.
4. Set these environment variables (Render → firstgear → Environment):

   | Variable | Value |
   | --- | --- |
   | `WHATSAPP_ENABLED` | `true` |
   | `WHATSAPP_PHONE_NUMBER_ID` | Phone number ID (not the phone number) from WhatsApp → API Setup |
   | `WHATSAPP_ACCESS_TOKEN` | The permanent token |
   | `WHATSAPP_APP_SECRET` | App settings → Basic → App secret, used to verify webhook signatures |
   | `WHATSAPP_VERIFY_TOKEN` | Any long random string you choose |
   | `WHATSAPP_TEMPLATE_NAME` | e.g. `firstgear_update` (optional) |
   | `WHATSAPP_TEMPLATE_LANGUAGE` | Template language code, default `en` |
   | `WHATSAPP_DEFAULT_COUNTRY_CODE` | Prefix for 10-digit local numbers, default `91` |

5. In WhatsApp → Configuration → Webhook, set the callback URL to `https://<your-host>/api/v1/integrations/whatsapp/webhook`, enter the same verify token, then subscribe to the **messages** field.
6. Check `GET /api/v1/integrations/whatsapp/status` as an admin: `sending_enabled` and `webhook_ready` should both be `true`.

## Safety

- The webhook rejects any request whose `X-Hub-Signature-256` HMAC doesn't match the app secret, and payloads over 1 MB.
- Provider errors are reduced to Meta's numeric error code. Tokens and message text are never stored in error details.
- Learners' numbers come from their student record. Ten-digit numbers get the default country code, and anything that isn't a valid E.164 number is skipped.
- Notifications without consent, or of other event types, stay in-app only.

## Limitations

- Only text, button and list replies are read as text. Media messages are recorded as `[image message]` and similar.
- Parents and instructors don't receive WhatsApp notifications because the app has no phone number for them.
- This was tested with a mocked Graph API (`backend/tests/test_whatsapp.py`). Send one real message from a test number before relying on it.
