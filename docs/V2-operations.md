# FirstGear V2 operations

Run these commands from the repository root using Docker Compose v2 or newer. The default project is `firstgearv2`. Keep V2 on its own volumes. It ignores the development `DATABASE_URL`, `POSTGRES_PORT` and other V1 settings. Check for an exported `COMPOSE_PROJECT_NAME` or `COMPOSE_FILE` before starting. Neither the API nor the worker needs a third-party provider.

## Local setup

```sh
docker compose config --quiet
docker compose build api
docker compose up -d --wait
docker compose exec api python -m app.modules.identity.bootstrap
curl -fsS http://127.0.0.1:8186/health/db
```

Create the administrator once using the interactive prompt and a unique password of at least 15 characters. Open [FirstGear](http://localhost:8186) on this machine. The local ports `V2_WEB_PORT` and `V2_DB_PORT` default to 8186 and 55438 and bind only to loopback. The development database password is public in Compose. For any shared environment set `V2_DB_PASSWORD` to a unique URL-safe random value **before** the first PostgreSQL start. Changing the environment later does not rotate a persisted database password.

## Browser setup for a new school

On a fresh deployment, set `FIRSTGEAR_OWNER_SETUP_CODE` to a private random value of 24 to 128 characters and share it with the school owner. For Compose, set it before starting the containers and skip the interactive bootstrap command. For a hosted deployment, set it in the API service environment. The owner opens **Sign in → Set up a new school** and uses the code to create the first Owner login. Registration closes as soon as an Owner exists. Remove the setup code from the deployment environment after onboarding.

The Owner adds managers, technical staff and instructors under **Manage accounts → Add an employee**. Save an hourly rate and share the temporary password displayed after creation. Employees choose a new password on first sign-in. If the password expires or is lost, an Owner can issue another one from the employee’s account.

## Password reset email

Configure `PUBLIC_APP_URL` with the school’s HTTPS origin and set `SMTP_HOST`, `SMTP_PORT`, and `SMTP_SENDER` in the backend environment. Set `SMTP_SECURITY=starttls` or `tls` to match the mail server, and provide `SMTP_USER` and `SMTP_PASSWORD` together if the server requires authentication. Reset emails contain a single-use link that expires after 30 minutes. Redeeming a link signs out all prior sessions. Local development can use `SMTP_SECURITY=local` with a mail catcher on loopback.

The API builds the React bundle and serves it on the same origin as FastAPI. Its entrypoint applies Alembic migrations before serving traffic. Run a single migration owner during updates. PostgreSQL stores registrations and private document bytes in `postgres_data`. Learning PDFs live under `/app/uploads` in `private_uploads`. The application runs as UID 10001. Both volumes survive container replacement and ordinary `docker compose down`. Avoid `down -v` on any project with real data.

If a rootless Docker builder cannot resolve package registry hosts while the host can, use `docker build --network host -t firstgearv2-app:local .` on a trusted Linux builder and then `docker compose up -d --no-build --wait`. Match the image prefix to your Compose project name.

## Health and processing

```sh
docker compose ps
docker compose logs --tail 100 api worker
docker compose exec api alembic current
docker compose run --rm --no-deps worker python -m app.modules.notifications.worker --once
```

`/health` checks the HTTP process. `/health/db` executes a database query. The worker starts after API readiness. Its container check verifies database connectivity and the process must remain running. Inspect logs for individual batch failures. The one-shot command runs a real processing cycle, including eligible external deliveries if an approved adapter is installed. Default providers are disabled. A live gateway must handle repeated notification ID and channel pairs idempotently if a process fails between an external send and the database commit. Scheduling and delivery batches run every ten seconds, due calls every minute, and reminder scans every fifteen minutes.

## Optional public HTTPS

Point a dedicated hostname at the server. Allow inbound TCP 80 and 443 and optionally UDP 443. Keep the database and direct HTTP port private. Use a new project or provision the database password before initialization. Create a private environment file outside the checkout with mode 600, substituting your hostname and a password generated with `openssl rand -hex 32`.

```sh
V2_HOST=school.example.org
V2_DB_PASSWORD=replace_with_generated_hex
```

Use the same environment and Compose files for subsequent commands in that shell.

```sh
export COMPOSE_ENV_FILES="$HOME/.firstgear-v2.env"
export COMPOSE_FILE=compose.yaml:deploy/https.yaml
docker compose config --quiet
docker compose build api
docker compose up -d --wait
docker compose logs --tail 50 proxy
```

Caddy provisions HTTPS and stores certificate state in named volumes. This override enables Secure session cookies and restricts CORS to the public HTTPS origin. Verify the public `/health/db` endpoint and sign in from the intended phone before sharing it. Protect the Docker daemon and environment file. Do not publish expanded Compose configuration or logs containing secrets.

## Consistent backup and restore

Schedule a quiet maintenance window and stop all writers, including external scripts. Keep PostgreSQL running. The scripts require POSIX shell, Docker Compose and `sha256sum`. Use an encrypted location outside the repository. The backup contains private documents, active session records and password hashes.

```sh
backup="$HOME/firstgear-$(date -u +%Y%m%dT%H%M%SZ)"
docker compose stop worker api
deploy/backup.sh "$backup"
docker compose start api worker
```

The script writes a custom PostgreSQL dump, upload archive and checksums into a new private directory. The checksum verifies file integrity only. Restore trusted backups exclusively. Preserve protected copies of the deployment configuration and DNS details separately.

Rehearse on a **new project** with unused local ports. Run the following in a separate shell without the public proxy override. Keep the original volumes untouched until the restored instance and private files are verified.

```sh
unset COMPOSE_FILE COMPOSE_ENV_FILES
export COMPOSE_PROJECT_NAME=firstgearv2recovery
export V2_WEB_PORT=18186 V2_DB_PORT=55439
export V2_DB_PASSWORD="$(openssl rand -hex 32)"
docker compose build api
docker compose up -d --wait postgres
deploy/restore.sh "$HOME/firstgear-YYYYMMDDTHHMMSSZ"
docker compose up -d --wait
curl -fsS http://127.0.0.1:18186/health/db
```

Retain the new password securely if keeping this environment. Both scripts refuse running API or worker containers. Restore refuses existing user tables and nonempty upload volumes. If archive extraction fails after SQL restore, start again in a new project. Check the migration revision, a known registration, an authorized document download and one learning PDF. For a version rollback use a pre-upgrade backup with its matching application release. Avoid running destructive downgrades on the only copy of school data.
