#!/bin/sh
# Only restore trusted backups into unused volumes with PostgreSQL already healthy.
set -eu
src=${1:?Supply a trusted backup directory}
(cd "$src" && sha256sum --check SHA256SUMS)
running=$(docker compose ps --services --status running)
if printf '%s\n' "$running" | grep -Eq '^(api|worker)$'; then
    echo 'Stop application writers before restoring.' >&2
    exit 1
fi
tables=$(docker compose exec -T postgres psql -XAt -U firstgear -d firstgear -v ON_ERROR_STOP=1 \
    -c "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema')")
if [ "$tables" != 0 ]; then
    echo 'Target database is not empty. Choose a new Compose project.' >&2
    exit 1
fi
docker compose run --rm -T --no-deps api python -c \
    'from pathlib import Path; import sys; sys.exit("Upload volume is not empty.") if any(Path("/app/uploads").iterdir()) else None'
docker compose exec -T postgres pg_restore -U firstgear -d firstgear \
    --single-transaction --no-owner --no-privileges < "$src/database.dump"
docker compose run --rm -T --no-deps api tar --no-same-owner -C /app/uploads -xf - < "$src/uploads.tar"
echo 'Restore complete. Start the API and worker to apply any newer migrations.'
