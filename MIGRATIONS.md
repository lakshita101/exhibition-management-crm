# Database migration and deployment runbook

The CRM keeps its established SQLite auto-bootstrap for local development. Staging and production use PostgreSQL and Alembic. Never run a production migration without a verified backup and a tested rollback window.

## Environment model

Use the matching templates and store actual secrets in the deployment platform, not Git:

- Local backend: `backend/.env.example` → `backend/.env`
- Staging backend: `backend/.env.staging.example`
- Production backend: `backend/.env.production.example`
- Frontend development proxy: `frontend/.env.example`
- Staging/production proxy examples: `frontend/.env.staging.example`, `frontend/.env.production.example`

Local keeps `RUN_STARTUP_SCHEMA_COMPATIBILITY=true`. Staging and production must use `false`; the release process runs `alembic upgrade head` before starting the API.

## Fresh PostgreSQL deployment

From `backend`, with `DATABASE_URL` pointing to an empty PostgreSQL database:

```bash
python -m alembic -c alembic.ini upgrade head
python -m alembic -c alembic.ini current
```

The current revision must be `20260927_0005 (head)` before the API is started.

## Copy the current CRM database to PostgreSQL

1. Stop writes to the current CRM.
2. Back up and verify the source database.
3. Create an empty target PostgreSQL database owned by the CRM database user.
4. Run preflight (no data is changed):

```bash
cd backend
SOURCE_DATABASE_URL='sqlite:///./auth_app.db' \
TARGET_DATABASE_URL='postgresql://crm_user:password@db-host:5432/globesctive_crm' \
python scripts/migrate_database.py
```

For a PostgreSQL source, use its PostgreSQL URL as `SOURCE_DATABASE_URL`. After preflight succeeds, perform the guarded copy:

```bash
SOURCE_DATABASE_URL='sqlite:///./auth_app.db' \
TARGET_DATABASE_URL='postgresql://crm_user:password@db-host:5432/globesctive_crm' \
python scripts/migrate_database.py --execute
```

The utility refuses to overwrite a non-empty target, copies only matching schema columns in dependency order in one target transaction, verifies each copied table's row count, and resets PostgreSQL sequences. Any copy or verification error rolls back the target transaction. Uploaded files are not stored in SQL; copy `APP_DATA_DIR` separately while writes are stopped and preserve file permissions.

## PostgreSQL-to-PostgreSQL native alternative

For a same-version full PostgreSQL move, use provider snapshots or `pg_dump`/`pg_restore`. Restore into an empty database, then record and verify the baseline:

```bash
DATABASE_URL='postgresql://...' python -m alembic -c alembic.ini stamp 20260830_0001
DATABASE_URL='postgresql://...' python -m alembic -c alembic.ini current
```

Do not stamp a database whose schema has not been compared with the current models.

## Verification before cutover

- Compare row counts for users, leads, clients, exhibitions, booths, quotations, invoices, payments, design requests, documents, notifications, and audit events.
- Log in through staging and verify RBAC, refresh/logout, one read and one safe write per role.
- Preview/download uploaded files from the copied durable data directory.
- Verify quotation/design/invoice email and WhatsApp webhook configuration with test recipients.
- Run `python -m unittest discover -s tests` and the frontend production build.
- Switch DNS only after the target backup and rollback procedure are confirmed.

## Future schema changes

Create a revision, review its generated SQL, test it on a restored production snapshot, and deploy it before application processes:

```bash
python -m alembic -c alembic.ini revision --autogenerate -m "describe change"
python -m alembic -c alembic.ini upgrade head
```

Never edit an Alembic revision that has already run in staging or production; add a new revision instead.
