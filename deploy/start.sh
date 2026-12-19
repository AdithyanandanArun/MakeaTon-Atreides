#!/bin/sh
set -eu

alembic upgrade head
if [ -n "${FIRSTGEAR_ADMIN_EMAIL:-}" ] || [ -n "${FIRSTGEAR_ADMIN_PASSWORD:-}" ]; then
    python -m app.modules.identity.bootstrap --from-env
fi
exec uvicorn app.main:app --no-access-log --host 0.0.0.0 --port "${PORT:-8000}" --forwarded-allow-ips "${FORWARDED_ALLOW_IPS:-127.0.0.1}"
