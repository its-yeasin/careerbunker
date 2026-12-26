#!/usr/bin/env bash
# Back up the database and uploaded files.  Usage: ./scripts/backup.sh [/backups]
set -euo pipefail
DEST="${1:-./backups}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$DEST"
cd "$(dirname "$0")/.."
[ -f .env ] && set -a && . ./.env && set +a

DB_URL="${DATABASE_URL:-sqlite:///backend/var/careerbunker.db}"
case "$DB_URL" in
  postgres*)
    pg_dump --no-owner --format=custom "$DB_URL" > "$DEST/careerbunker-$STAMP.dump"
    ;;
  sqlite*)
    DB_PATH="${DB_URL#sqlite:///}"
    sqlite3 "$DB_PATH" ".backup '$DEST/careerbunker-$STAMP.db'" 2>/dev/null \
      || python3 -c "import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d)" "$DB_PATH" "$DEST/careerbunker-$STAMP.db"
    ;;
esac

STORAGE="${STORAGE_LOCAL_PATH:-backend/var/storage}"
if [ "${STORAGE_BACKEND:-local}" = "local" ] && [ -d "$STORAGE" ]; then
  tar -czf "$DEST/storage-$STAMP.tar.gz" -C "$STORAGE" .
fi
echo "Backup written to $DEST ($STAMP)"
