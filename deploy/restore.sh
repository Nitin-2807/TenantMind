#!/usr/bin/env bash
# Restore TenantMind's data from a folder written by deploy/backup.sh.
#
#   ./deploy/restore.sh deploy/backups/20261225-040407
#
# This REPLACES the current database, vectors and uploaded files with the
# backup's. Anything created after that backup is lost. The script asks you
# to type "restore" before it changes anything.
set -euo pipefail

if [ $# -ne 1 ]; then
  echo "usage: $0 <backup folder>" >&2
  exit 2
fi
src="$(cd "$1" && pwd)"
for f in postgres.dump qdrant.snapshot storage.tar.gz; do
  [ -f "$src/$f" ] || { echo "missing $src/$f" >&2; exit 1; }
done

cd "$(dirname "$0")"
trap 'echo "Restore stopped with an error. Start the app again with: docker compose up -d" >&2' ERR
read -r -p "Replace ALL current TenantMind data with $src? Type 'restore' to go on: " answer
[ "$answer" = "restore" ] || { echo "Cancelled."; exit 1; }

echo "Stopping the app (databases stay up)..."
docker compose stop caddy web api worker reconciler

echo "Restoring PostgreSQL..."
docker compose exec -T postgres pg_restore -U tenantmind -d tenantmind --clean --if-exists --no-owner < "$src/postgres.dump"

echo "Restoring uploaded files..."
docker compose run --rm --no-deps -T --entrypoint sh api -c 'find /data/storage -mindepth 1 -delete && tar -xzf - -C /data/storage' < "$src/storage.tar.gz"

echo "Restoring Qdrant..."
docker compose stop qdrant
docker compose run -d --no-deps --name tenantmind-qdrant-restore \
  -v "$src/qdrant.snapshot:/restore.snapshot:ro" \
  qdrant ./entrypoint.sh --storage-snapshot /restore.snapshot --force-snapshot > /dev/null
# The restore runs while Qdrant starts; wait for it to answer, then hand the
# data back to the normal service.
for _ in $(seq 1 60); do
  if docker exec tenantmind-qdrant-restore bash -c '</dev/tcp/127.0.0.1/6333' 2>/dev/null; then break; fi
  sleep 2
done
docker logs tenantmind-qdrant-restore 2>&1 | grep -i -E "recover|snapshot" | tail -5 || true
docker stop tenantmind-qdrant-restore > /dev/null
docker rm tenantmind-qdrant-restore > /dev/null

echo "Starting everything again..."
docker compose up -d --no-build
echo "Restore finished. Check with: docker compose ps"
