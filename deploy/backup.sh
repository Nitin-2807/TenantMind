#!/usr/bin/env bash
# Back up TenantMind's data into deploy/backups/<date>/:
#   postgres.dump   the database (users, tenants, documents, history)
#   qdrant.snapshot all vector collections
#   storage.tar.gz  the uploaded files
#
# Run from anywhere while the stack is up:
#   ./deploy/backup.sh
# Keeps the newest 7 backups. Copy the folder off the server as well; a backup
# on the same disk does not survive losing the server.
set -euo pipefail

cd "$(dirname "$0")"
stamp="$(date +%Y%m%d-%H%M%S)"
dest="backups/$stamp"
mkdir -p "$dest"

echo "Backing up PostgreSQL..."
docker compose exec -T postgres pg_dump -U tenantmind -d tenantmind --format=custom > "$dest/postgres.dump"

echo "Backing up Qdrant..."
snapshot="$(docker compose exec -T api python - <<'PY'
import json, os, urllib.request
req = urllib.request.Request(
    "http://qdrant:6333/snapshots?wait=true",
    method="POST",
    headers={"api-key": os.environ["QDRANT_API_KEY"]},
)
with urllib.request.urlopen(req, timeout=600) as resp:
    print(json.load(resp)["result"]["name"])
PY
)"
docker compose cp "qdrant:/qdrant/snapshots/$snapshot" "$dest/qdrant.snapshot"
docker compose exec -T api python - "$snapshot" <<'PY'
import os, sys, urllib.request
req = urllib.request.Request(
    f"http://qdrant:6333/snapshots/{sys.argv[1]}",
    method="DELETE",
    headers={"api-key": os.environ["QDRANT_API_KEY"]},
)
urllib.request.urlopen(req, timeout=60)
PY

echo "Backing up uploaded files..."
docker compose exec -T api tar -czf - -C /data/storage . > "$dest/storage.tar.gz"

# Keep the newest 7 backups.
ls -1d backups/*/ | sort | head -n -7 | xargs -r rm -rf

echo "Backup written to deploy/$dest"
ls -lh "$dest"
