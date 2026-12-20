# Hosted checkout delivery evidence

Status: **test-mode checkout only**. The gateway refund flow is not implemented, creation with no matching provider order requires manual investigation, and provider integration and concurrent payment races have not been verified. Existing billing refunds only record ledger entries and do not initiate a gateway refund. Do not use them as proof that money was returned. No external database, provider account, demo, or live traffic was accessed.

## Integration contract

- The central API router mounts the checkout router once. Students open Checkout under Operations.
- Apply migration `v3_checkout` after `v3_delivery`; it creates `billing_checkout_orders`. The order model is included with the billing models for Alembic autogeneration.
- Install the backend dependencies, including the official `razorpay` SDK. Set `CHECKOUT_PROVIDER=razorpay`, `RAZORPAY_KEY_ID=rzp_test_...`, `RAZORPAY_KEY_SECRET`, and a separate `RAZORPAY_WEBHOOK_SECRET` via secret configuration. Only test keys are accepted. `CHECKOUT_PROVIDER=sandbox` works only when `APP_ENV=development`; sandbox confirmation creates simulated accounting credit and must never be enabled in other environments. Do not expose the secret to the browser.
- The existing notification worker runs checkout reconciliation. It commits checkout state, payment, allocation and credit changes atomically. For Docker Compose, set the checkout variables in the root environment file. For Render, set them in the service environment and subscribe to `payment.captured` at `/api/v1/billing/checkout/webhooks/razorpay` using the same webhook secret.

## API

All paths below are relative to the existing API prefix. Authentication is the existing operations profile dependency. Students may only access their own invoices; staff, managers and owners may access any invoice. Instructors and parents are denied.

- `POST /billing/checkout/orders`: `{invoice_id, amount: "50.00", idempotency_key: UUID}`. An order represents a full or partial amount of an invoice; only one creating/pending attempt per invoice is permitted. Response includes local order ID, test provider order ID, public key ID, amount and status.
- `POST /billing/checkout/orders/{id}/confirm`: `{payment_id, signature}`. The stored provider order ID is used for official SDK signature verification; the provider payment must be captured and match order, INR amount, and UPI or card method. The existing billing `record_payment` handles the accounting entry, allocation and credit issuance with a deterministic idempotency key. A not-yet-captured payment stays pending.
- `POST /billing/checkout/webhooks/razorpay`: accepts signed `payment.captured` webhooks. The SDK verifies `X-Razorpay-Signature` against the raw body before parsing; matching captured payments settle atomically, and duplicate deliveries reuse the existing payment. Other signed event types are ignored. Configure this endpoint in the provider dashboard.
- `POST /billing/checkout/reconcile`: staff/manager/owner only. Scans pending orders and uses provider payment fetch results to settle captured payments. It does not reconcile refunds or orders left in `creating`.

## Verification

From `backend`, run `../.venv/bin/python -m pytest -q tests/test_checkout.py`: **7 passed** against in-memory SQLite. A mocked webhook adapter covers invalid signatures, duplicate delivery, mismatched payment IDs and a simulated commit failure with rollback; it does not exercise the actual SDK or PostgreSQL concurrency. These cover a partial sandbox payment and duplicate confirmation, student ownership, invalid sandbox confirmation, pending reconciliation, and sandbox denial outside development. They do not prove PostgreSQL concurrency behavior, SDK calls, checkout rendering, signature validation, real provider workflows, or refund handling.

Manual integration steps, after the unfinished items are resolved: install the SDK; register router and UI; migrate an isolated local database; configure development sandbox; create a student invoice, start a partial order and confirm it; retry confirmation and verify a single payment/allocation and appropriate credits; confirm another student cannot access it. With a separately provisioned Razorpay test account and explicit authorization, use test credentials and the provider's test payment methods, test successful and failed signatures, delayed capture, provider outages, duplicate callbacks, and recovery after lost responses. No such provider traffic was performed here.

## Known limitations requiring completion

1. Gateway refunds, including durable idempotent initiation, provider status reconciliation, and coordinated accounting reversal, are absent.
2. An order creation timeout can leave a `creating` order indefinitely. The worker now looks up matching provider orders by receipt, currency and amount. There is no safe automatic resolution if the provider returns no match; never create a replacement without investigating the provider first.
3. Staff payments, adjustments and refunds for an invoice are blocked while checkout is open. Reconcile the order before changing the invoice balance. The same learner can reopen a pending order by choosing the original invoice and amount.
4. Concurrency, payment and refund races, SDK behavior, migration upgrade/downgrade, browser behavior and provider test mode need integration verification. Provider order creation, confirmation and reconciliation have not been exercised against the official SDK.
5. Checkout loads Razorpay's hosted script; a deployment must configure its own content security policy and validate payment method availability with Razorpay. Google Pay availability depends on provider configuration and device.
6. Scheduled reconciliation handles known provider orders. Refund UI, cancellation and final resolution of orphaned orders remain open.

Provider references consulted: [official Python signature verification](https://github.com/razorpay/razorpay-python/blob/master/documents/paymentVerfication.md), [Razorpay order integration](https://razorpay.com/docs/payments/orders), [payment status and capture](https://razorpay.com/docs/api/payments/fetch-payment-expanded-card), and [refund idempotency guidance](https://razorpay.com/blog/payment-gateway-webhooks-india/).
