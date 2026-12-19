# HTTP privacy and login limits

All API responses use `Cache-Control: private, no-store`. The API also returns `X-Request-ID`, `Referrer-Policy: no-referrer` and `X-Content-Type-Options: nosniff`. Request logs include a generated ID, route template, method, elapsed milliseconds and status. Unknown paths are labelled `unmatched`. Neither invitation tokens nor query strings, credentials or request bodies belong in access logs. Keep raw URL logging off at the proxy, APM and web server. Application access logging replaces Uvicorn's default access log.

The operations dependency checks the active profile against the authenticated role. Guardians use the linked-learner endpoints. Access is rechecked on each request. A guardian account cannot read the general billing, fleet, booking or enrolment APIs, even if an old operations profile has a privileged role.

## Authentication budget

The default fixed window is one UTC minute. Limits count all requests that reach the authentication dependency, including unsuccessful attempts, independently for each action and source network.

| Action | Requests per minute |
| --- | ---: |
| Sign in | 30 |
| Preview an invitation | 30 |
| Sign up | 12 |
| Activate an invitation | 12 |
| Change a password | 12 |

A client exhausting its allowance receives HTTP 429 with a `Retry-After` interval in seconds. Rotating invitation tokens does not reset the allowance. IPv4 addresses are counted individually and IPv6 uses the /64 network. Devices sharing a public address also share its allowance. A fixed window permits a burst around a minute boundary. Apply a separate sustained edge limit and request size cap for public internet deployments.

The `v2_security` migration creates `auth_budgets`. PostgreSQL atomically increments the counter in its own short transaction, so application rollbacks, restarts and multiple workers cannot grant extra attempts. All replicas must share the database and have synchronized clocks. Expired counters are removed in batches of up to 100 when a new window is used. A database failure returns HTTP 503. Keys are hashes of the source network and action. Treat these hashes as pseudonymous data and restrict access to backups accordingly.

## Reverse proxy requirements

The app uses the ASGI client address and never parses forwarded headers itself. When terminating TLS at a proxy, configure Uvicorn's `FORWARDED_ALLOW_IPS` with only the trusted proxy's address or isolated network. The proxy must overwrite untrusted forwarding headers. Restrict direct API access to trusted peers. Avoid a wildcard on a directly reachable port. Without this configuration all clients may share the proxy's budget. Verify the deployment from two independent clients before opening access.

Run the isolated policy checks from `backend` with `PYTHONPATH=. ../.venv/bin/pytest -q tests/test_http_policy.py`.
