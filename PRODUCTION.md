# Production operation

## Processes

- `release` runs `alembic upgrade head` before a new release becomes active.
- `web` serves the FastAPI API and the compiled Vite frontend.
- `worker` runs all scheduled CRM jobs. PostgreSQL advisory locking elects one active scheduler even if more than one worker process starts, preventing duplicate sends and state transitions.
- Never enable `RUN_IN_PROCESS_BACKGROUND_WORKER` in staging or production.

## PostgreSQL backups

Production PostgreSQL backups are database-provider managed, not files copied by the web process. For Heroku, after creating the PostgreSQL add-on, run:

```bash
./scripts/configure_heroku_postgres_backups.sh YOUR_HEROKU_APP
heroku pg:backups:capture --app YOUR_HEROKU_APP
heroku pg:backups:download --app YOUR_HEROKU_APP
```

The daily schedule runs at 02:00 Asia/Kolkata. Heroku retains backups according to the selected PostgreSQL plan. Test restoration into a temporary database before relying on it:

```bash
heroku addons:create heroku-postgresql:essential-0 --app YOUR_STAGING_APP
heroku pg:backups:restore b001 DATABASE_URL --app YOUR_STAGING_APP --confirm YOUR_STAGING_APP
heroku run 'cd backend && alembic -c alembic.ini current' --app YOUR_STAGING_APP
```

The CRM intentionally skips its SQLite file-copy scheduler when connected to PostgreSQL; this prevents false “backup failed” records and duplicate backup systems.

## Public URLs and email

Set `PUBLIC_APP_URL` and `PUBLIC_API_URL` to the public HTTPS CRM origin. All design-review, quotation-response and other client action links are built from `PUBLIC_APP_URL`. `CORS_ALLOWED_ORIGINS` must list explicit public HTTPS origins; wildcards, localhost and private addresses are rejected in staging/production.

Set SMTP credentials in environment/config vars. Verify from staging by sending a design review or quotation to a controlled real client test address and opening its action link from a device not connected to the development machine.

## Release verification

1. `heroku run 'cd backend && alembic -c alembic.ini current' --app APP`
2. `curl -fsS https://APP-DOMAIN/health`
3. Confirm one `web` and one `worker` process are running.
4. Run a staging email/action-link test.
5. Capture and restore a PostgreSQL backup into staging.

## Migration safety gate

The data-copy utility validates the source against the current PostgreSQL
foreign-key model before copying any rows. It refuses to guess, delete, or
silently null historical relationships. Run the dry preflight and resolve any
reported legacy orphan records against a reviewed database backup before the
production cutover:

```bash
cd backend
./.venv/bin/python scripts/migrate_database.py \
  --source sqlite:////absolute/path/to/auth_app.db \
  --target "$STAGING_DATABASE_URL"
./.venv/bin/python scripts/migrate_database.py \
  --source sqlite:////absolute/path/to/auth_app.db \
  --target "$STAGING_DATABASE_URL" --execute
```

The current local database contains seven historical booth bookings and four
quotations whose referenced booth records were previously deleted. This is a
data-remediation gate, not an Alembic failure: the complete Alembic chain has
been rehearsed successfully on an empty UTF-8 PostgreSQL database. Do not edit
the migration utility to bypass this check. Reconcile those records with the
business owner, then rerun the rehearsal and compare table counts and key
relationships before scheduling the cutover.
