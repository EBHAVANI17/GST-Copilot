#!/usr/bin/env bash
# Restore a backup made by scripts/backup.sh (M12, docs/runbooks/backup-restore.md).
#
#   DATABASE_URL=postgresql://gst:gst@localhost:5432/gst_copilot \
#     scripts/restore.sh backups/gst_copilot-20261215T020000Z.dump --yes
#
# REPLACES everything in the target database with the backup, in one transaction: if any
# step fails, the database is left as it was. Then runs migrations, so an older backup is
# brought up to the running code's schema. Stop the API and worker first.
set -euo pipefail

dump="${1:?Usage: scripts/restore.sh BACKUP_FILE --yes}"
: "${DATABASE_URL:?Set DATABASE_URL}"
PG_URL="${DATABASE_URL/+asyncpg/}"

# pg_dump/pg_restore must match the server's major version: a newer pg_dump writes
# settings (e.g. transaction_timeout in 17) that an older server rejects on restore.
server_major="$(psql "$PG_URL" -tA -c "SHOW server_version_num" | cut -c1-2)"
tool_major="$(pg_restore --version | grep -oE '[0-9]+' | head -1)"
if [ "$server_major" != "$tool_major" ]; then
  echo "pg_restore is version $tool_major but the server is $server_major." >&2
  echo "Use matching client tools (e.g. PATH=/usr/lib/postgresql/$server_major/bin:\$PATH)." >&2
  exit 3
fi

if [ "${2:-}" != "--yes" ]; then
  echo "This replaces ALL data in ${PG_URL%%\?*} with $dump."
  echo "Run again with --yes to go ahead."
  exit 2
fi
pg_restore --list "$dump" > /dev/null

psql "$PG_URL" -v ON_ERROR_STOP=1 -q -c "CREATE EXTENSION IF NOT EXISTS vector"
pg_restore --clean --if-exists --no-owner --no-privileges --single-transaction \
  --exit-on-error --dbname="$PG_URL" "$dump"
echo "Restored $dump"

if command -v alembic > /dev/null; then
  # The app's migrations use the async driver.
  ASYNC_URL="${PG_URL/postgresql:\/\//postgresql+asyncpg://}"
  DATABASE_URL="$ASYNC_URL" alembic upgrade head
fi
