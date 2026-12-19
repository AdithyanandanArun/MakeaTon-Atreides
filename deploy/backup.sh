#!/bin/sh
# Run at the repository root with API and worker stopped. Keep secrets outside Git.
set -eu
umask 077
dest=${1:?Supply a new backup directory outside the repository}
running=$(docker compose ps --services --status running)
if printf '%s\n' "$running" | grep -Eq '^(api|worker)$'; then
    echo 'Stop application writers before backing up.' >&2
    exit 1
fi
mkdir "$dest"
docker compose exec -T postgres pg_dump -U firstgear -d firstgear --format=custom > "$dest/database.dump"
docker compose run --rm -T --no-deps api tar -C /app/uploads -cf - . > "$dest/uploads.tar"
(cd "$dest" && sha256sum database.dump uploads.tar > SHA256SUMS)
echo "Backup ready in $dest"
