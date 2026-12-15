# Runbook: backups and restore

Everything lives in one Postgres database (ADR 0002): the law index, firms, members,
clients, tasks, activity and Ask Law logs. One dump covers it all. Uploaded registers and
invoices are never stored, so there is nothing else to back up. Redis holds only job
queues and rate-limit counts, and can be lost.

## Daily backup

```bash
DATABASE_URL=postgresql://gst:PASSWORD@db-host:5432/gst_copilot \
BACKUP_DIR=/var/backups/gst KEEP_DAYS=14 \
  scripts/backup.sh
```

- Writes `gst_copilot-<UTC time>.dump`. This is pg_dump's custom format: compressed, and
  restorable one table at a time.
- Checks that the dump can be read back, then deletes dumps older than `KEEP_DAYS`.
- Needs `pg_dump`/`pg_restore` of the server's major version (16).
- Schedule it daily, for example with cron at 02:13 local time:
  `13 2 * * * cd /srv/gst-copilot && DATABASE_URL=... scripts/backup.sh >> /var/log/gst-backup.log 2>&1`
- **Copy each dump off the machine** (object storage, another region). A backup on the
  same disk as the database protects against mistakes, not against losing the disk.
- Dumps contain personal data. Store them encrypted, and only where your data
  processing agreement allows. Keep them no longer than your retention policy says
  (ADR 0035).
- On a managed Postgres service, its point-in-time recovery is better for "undo the
  last hour". Keep these dumps as the portable copy.

## Restore

1. Stop the API and the worker so nothing writes during the restore:
   `docker compose stop api worker`.
2. Restore. This replaces **all** data in the target database:

   ```bash
   DATABASE_URL=postgresql://gst:PASSWORD@db-host:5432/gst_copilot \
     scripts/restore.sh /var/backups/gst/gst_copilot-20261215T021300Z.dump --yes
   ```

   - It runs in one transaction. If any step fails, the database is left as it was.
   - Then it runs `alembic upgrade head`, so a backup from an older release is brought up
     to the running code's schema.
3. Start the API and worker again, then check `GET /ready` and sign in.

To restore a single firm deleted by mistake, don't restore over production:

- Restore into a scratch database instead (`createdb gst_restore`, then run the script
  against it).
- Export the firm from the scratch database with `GET /org/export` while signed in as its
  owner.
- Or copy its rows with `pg_dump --data-only -t ...` and a `WHERE org_id = ...` filter.
  Ask for a second pair of eyes before touching production.

## Test the backups

A backup is only as good as its last restore. Once a month:

- Restore the latest dump into a scratch database.
- Compare row counts of `organizations`, `users`, `clients` and `chunks` with
  production.
- Drop the scratch database.

## Monitoring

- `GET /metrics` exposes Prometheus metrics: request counts and latency by route, and the
  build version (ADR 0036).
- Set `METRICS_TOKEN` and scrape with `Authorization: Bearer <token>`, or block
  `/metrics` at your proxy.
- Useful alerts:
  - Ready check failing for more than 2 minutes.
  - Rate of 5xx responses above 1%.
  - p95 latency of `/ask` above 10 s.
  - Many 429s: either abuse, or limits set too low.
  - No backup file newer than 26 hours.
