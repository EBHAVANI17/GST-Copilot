#!/usr/bin/env bash
# Back up the GST Copilot database (M12, docs/runbooks/backup-restore.md).
#
#   DATABASE_URL=postgresql://gst:gst@localhost:5432/gst_copilot scripts/backup.sh
#
# Writes BACKUP_DIR/gst_copilot-YYYYmmddTHHMMSSZ.dump (pg_dump custom format: compressed,
# restorable table by table), checks that pg_restore can read it, and deletes dumps
# older than KEEP_DAYS. Needs pg_dump/pg_restore of the server's major version (16).
set -euo pipefail

: "${DATABASE_URL:?Set DATABASE_URL}"
BACKUP_DIR="${BACKUP_DIR:-./backups}"
KEEP_DAYS="${KEEP_DAYS:-14}"
# libpq does not understand SQLAlchemy's "+asyncpg" driver suffix.
PG_URL="${DATABASE_URL/+asyncpg/}"

# pg_dump/pg_restore must match the server's major version: a newer pg_dump writes
# settings (e.g. transaction_timeout in 17) that an older server rejects on restore.
server_major="$(psql "$PG_URL" -tA -c "SHOW server_version_num" | cut -c1-2)"
tool_major="$(pg_dump --version | grep -oE '[0-9]+' | head -1)"
if [ "$server_major" != "$tool_major" ]; then
  echo "pg_dump is version $tool_major but the server is $server_major." >&2
  echo "Use matching client tools (e.g. PATH=/usr/lib/postgresql/$server_major/bin:\$PATH)." >&2
  exit 3
fi

mkdir -p "$BACKUP_DIR"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
out="$BACKUP_DIR/gst_copilot-$stamp.dump"
tmp="$out.partial"

pg_dump --format=custom --no-owner --no-privileges --file="$tmp" "$PG_URL"
# A dump that cannot be listed cannot be restored: fail loudly now, not on restore day.
pg_restore --list "$tmp" > /dev/null
mv "$tmp" "$out"
echo "Backup written: $out ($(du -h "$out" | cut -f1))"

if [ "$KEEP_DAYS" -gt 0 ]; then
  find "$BACKUP_DIR" -name 'gst_copilot-*.dump' -type f -mtime +"$KEEP_DAYS" -print -delete
fi
