# Globesctive CRM — Current Implementation Reference

This document describes the application as implemented in this repository on 1 September 2026. The code, SQLAlchemy models, FastAPI OpenAPI schema, React screens, tests, and environment templates are the source of truth.

## 1. Architecture

```text
Browser (React/Vite)
  -> authClient + Axios (Bearer access token, automatic refresh)
  -> FastAPI routers and RBAC dependencies
  -> domain services/workflow functions
  -> SQLAlchemy ORM
  -> SQLite for local development or PostgreSQL for staging/production
  -> local/configured persistent file storage for uploads and generated files

Background worker (60-second cycle)
  -> reservation expiry, invoice overdue checks, scheduled notifications,
     outbound communication queue, scheduled reports, automatic backups

External services
  -> SMTP for intentional client emails
  -> Meta WhatsApp Cloud API + webhook for message delivery states
```

The frontend is a Vite single-page application in `frontend/`. The backend is a FastAPI application in `backend/`. Alembic owns deployed schema changes. Local development retains a compatibility schema path for the existing SQLite demo database.

## 2. Frontend structure

`frontend/src/App.jsx` restores the authenticated user and routes by role:

| Role | Root workspace |
|---|---|
| Administrator | `AdminDashboard` |
| Managing Director | `ManagingDirectorDashboard` |
| Sales Manager | `SalesManagerDashboard` |
| Sales Executive | `SalesExecutiveDashboard` |
| Finance Team | `FinanceDashboard` |
| Design Team | `DesignTeamDashboard` |

Shared feature components are mounted inside those role shells:

| Feature | Principal components | Connection |
|---|---|---|
| Authentication/profile | `LoginPage`, `ManagerProfile`, `UserDashboard`, `authClient.js` | `/auth/*`; refresh and logout are centralized in `authClient` |
| Leads | `LeadManagement`, `LeadWorkflow`, `LeadSalesSummary` | `/api/leads/*`; design requests begin from an eligible lead |
| Clients | `ClientManagement` | `/api/clients/*`; separates Design and Booth client presentation |
| Exhibitions | `ExhibitionManagement` | `/api/exhibitions/*` |
| Booths | `BoothManagement` | `/api/booths/*`; reservation, merge/split and attachments |
| Designs | `DesignTeamDashboard`, `DesignRequestWorkflow` | `/api/designs/*` and public `/api/design-review/*` |
| Quotations | `QuotationManagement` | `/api/quotations/*`; Booth and Design quotation tables |
| Invoices/payments | `InvoiceManagement` | `/api/invoices/*`, `/api/payments` |
| Tasks/calendar | `TaskCalendar` | `/api/tasks/*` |
| Documents | `DocumentManagement` | `/api/documents/*` |
| Notifications | `NotificationCenter` | `/api/notifications/*`, polled for near-real-time updates |
| Communications | `CommunicationCenter` | `/api/communications/*` |
| Reports/KPIs | `ReportsAnalytics`, `BusinessKPIDashboard` | `/api/reports/*`, `/api/dashboard/kpis` |
| Administration | `AdminDashboard`, `UserManagement`, `SystemAdministration`, `GovernanceManagement` | `/api/admin/*`, branding and governance endpoints |

`brandingService.js` polls public runtime branding/settings and applies permitted visual settings without a full reload. `Module22UI.css`, `StatusColors.css`, and module CSS files provide the common shell, status palette, responsive tables/forms, and accessible focus behavior.

## 3. Backend structure

- `backend/main.py`: app construction, CORS, static mounts, router registration, startup seeding/reconciliation, error envelope, and the background worker.
- `backend/app/config.py`: environment selection, paths, public URL, CORS, secrets, timezone, and deployment validation.
- `backend/app/database.py`: SQLAlchemy engine/session and SQLite/PostgreSQL selection.
- `backend/app/models.py`: the persisted domain model.
- `backend/app/schemas.py`: request/response validation models shared by routers.
- `backend/app/dependencies.py`: current-user, role, and permission guards.
- `backend/app/rbac.py`: permission catalog, role grants, inheritance, forced denials, and seed reconciliation.
- `backend/app/routers/`: domain endpoints and workflow transitions.
- `backend/app/email_service.py`: SMTP configuration and delivery.
- `backend/app/runtime_settings.py`: encrypted database settings with environment fallbacks.
- `backend/app/file_utils.py`: safe file naming and configured storage paths.
- `backend/migrations/`: Alembic environment and revisions.
- `backend/scripts/migrate_database.py`: transactional SQLite/PostgreSQL data-copy and verification utility.

All API errors are normalized to a user-facing `detail` message. Internal exceptions, database details, routes, and stack traces are not returned to normal CRM users.

## 4. Database structure

The current schema contains 69 application tables. Major aggregates and relationships are:

- Identity: `roles` 1—N `users`; `permissions` N—N `roles` through `role_permissions`; `users` 1—N `user_sessions` and `password_reset_codes`.
- Leads: `leads` references creator/assignee users and owns `lead_activities`, `lead_followups`, `lead_audit_logs`, and `lead_attachments`.
- Clients: `clients` may reference the originating lead and assigned executive; it owns contacts, communications, attachments, exhibition links, quotations, invoices, booth bookings, and design requests.
- Exhibitions/booths: `exhibitions` owns exhibitors, registrations, attachments, and booths. A booth references exhibition, category, assigned client, and sales executive; bookings, booth audit, and attachments reference the booth.
- Quotations: `client_quotations` references client, optional booth/exhibition/design/lead context, and sales executive. It owns line items, attachments, revisions, status history, delivery logs, and public response tokens.
- Invoices/payments: `invoices` references client and optional quotation/booking; it owns line items, payments, and audit entries. Payments drive balance and downstream Booth/Design-client closure rules.
- Designs: `design_requests` references client, lead, primary designer, and sales executive (booth/exhibition references are optional legacy context). It owns stage history, versions, feedback, and design tasks. Versions can reference document-library records; tasks reference assignee, creator, reviewer, and uploaded documents.
- Operations: sales tasks and task audits; business documents, versions, and document audits; notifications/preferences/delivery attempts; outbound communications/delivery logs/secure links; report history/schedules; settings/templates/lookups/backups/targets/system audit.
- Geographic lookups: countries 1—N states 1—N cities; industries and departments are reusable lookups.

Database constraints enforce identifiers and key uniqueness. Application validation adds workflow-dependent rules (for example draft-only deletion, booth uniqueness per exhibition, dates, reservation ownership, and payment limits).

## 5. Authentication and RBAC

Login issues a one-hour access JWT plus a refresh token tied to `user_sessions`. `authClient` attaches the access token to protected requests, performs one coordinated refresh after a 401, retries the original request, and clears the session only if refresh fails. Logout revokes the current refresh-token session. Password-reset codes are emailed to the registered address, expire, and are single-use.

Authorization is enforced server-side, not only by hidden buttons. The permission form is `module.action`, with wildcard matching. Important scope rules:

- Administrator: all permissions and exclusive settings/backup/branding management.
- Managing Director: read-only cross-module visibility, Executive/Business KPIs, financial reports, audit visibility, and approval views.
- Sales Manager: team-scoped sales/client/design work plus quotation approvals.
- Sales Executive: own/assigned sales data, Booth-client creation, design/quotation creation, and operational tasks.
- Finance Team: invoices, payments, finance reports, tasks/documents/communications; no general Leads/Clients access.
- Design Team: design requests/tasks/files and design reports; only supporting exhibition/booth visibility where granted.

## 6. API conventions and endpoint catalog

Protected endpoints require `Authorization: Bearer <access-token>`. List endpoints return role-scoped serialized records; detail endpoints return the complete record plus histories/attachments; create/update endpoints accept the corresponding Pydantic payload (or multipart file) and return the saved serialized record. Downloads return a file response. Public token endpoints validate hashed, expiring, single-purpose tokens.

Access abbreviations below: **Auth** = signed-in user; **Perm** = named RBAC permission enforced by the router; **Role** = explicit role allow-list; **Public token** = no CRM login but a valid expiring token. The screen column identifies the frontend consumer.

### Authentication and administration

| Method and path | Purpose / input -> output | Access | Screen |
|---|---|---|---|
| POST `/auth/login` | Email/password -> user, access token, refresh token | Public; rate-limited | Login |
| PATCH `/auth/me` | Profile fields -> updated current user | Auth | My Profile |
| POST/DELETE `/auth/me/profile-photo` | Multipart photo/remove -> updated profile | Auth | My Profile |
| POST `/auth/refresh` | Refresh token -> rotated access/refresh credentials | Refresh session | `authClient` |
| POST `/auth/logout` | Refresh token -> revoked session | Auth | Header sign-out |
| POST `/auth/forgot-password` | Registered email -> expiring code sent | Public; rate-limited | Forgot Password |
| POST `/auth/verify-reset-code` | Email + code -> verification token | Public | Forgot Password |
| POST `/auth/reset-password` | Verification token + new password -> reset/revocation result | Public token | Forgot Password |
| GET `/api/admin/roles` | Role list | Administrator | Users |
| GET/POST `/api/admin/users` | Filters / user payload -> users or created user | Administrator | Users |
| PATCH/DELETE `/api/admin/users/{id}` | User changes/delete -> updated/no content | Administrator | Users |
| PATCH `/api/admin/users/{id}/status` | Active state -> updated user | Administrator | Users |
| POST `/api/admin/users/{id}/reset-password` | New temporary password -> result | Administrator | Users |
| GET `/api/admin/dashboard/leads/summary` | Lead summary -> counts | Administrator | Admin dashboard data |

### Leads and clients

| Endpoint(s) | Purpose / input -> output | Access | Screen |
|---|---|---|---|
| GET/POST `/api/leads` | Search/filter or required lead fields -> role-scoped list/new auto-assigned lead | Perm `leads.read/create` | My Leads |
| GET/PATCH/DELETE `/api/leads/{id}` | Detail/update/draft-rule delete -> lead/no content | Perm `leads.read/update/delete`; ownership scope | Lead detail/editor |
| GET `/api/leads/reminders/today` | Today/overdue follow-ups -> reminder summary | Auth sales roles | My Leads |
| GET `/api/leads/options/executives` | Eligible executives -> options | Sales roles | Lead assignment |
| GET `/api/leads/duplicates/check` | Email/mobile -> duplicate result/warning | Sales roles | Lead form |
| GET `/api/leads/export/xlsx`; POST `/api/leads/import/xlsx` | Filters/file -> XLSX or import result | Sales roles | My Leads |
| POST `/api/leads/{id}/assign|archive|restore|convert` | Action payload -> transitioned lead | Sales roles; workflow rules | Lead actions |
| GET/POST `/api/leads/{id}/activities` | Activity list/payload -> timestamped history | Sales roles | Lead workflow |
| GET/POST `/api/leads/{id}/attachments`; GET `.../{attachment_id}/download` | File metadata/upload/download | Sales roles | Lead workflow |
| POST `/api/leads/{id}/followups`; PATCH `.../{followup_id}` | Follow-up payload/complete -> logged reminder | Sales roles | Lead workflow/reminders |
| GET/POST `/api/clients` | Filters or Booth-client form -> scoped clients/new client | Perm `clients.read/create` | My Clients |
| GET/PATCH `/api/clients/{id}` | Full client record/update -> client | Perm `clients.read/update`; scope | Client detail |
| GET `/api/clients/options/sales-executives|exhibitions` | Related options -> lists | Client-access roles | Client forms |
| POST/GET `/api/clients/{id}/logo` | Multipart logo -> metadata/image | Client update/read | Client profile |
| POST `/api/clients/{id}/archive|restore` | Action -> updated client | Client update | My Clients |
| POST `/api/clients/{id}/contacts|communications|exhibitions` | Subrecord payload -> updated detail | Client update | Client detail |
| POST `/api/clients/{id}/attachments`; GET `.../{attachment_id}/download` | Agreement/brochure upload/download | Client update/read | Client detail |

### Exhibitions and booths

| Endpoint(s) | Purpose / input -> output | Access | Screen |
|---|---|---|---|
| GET/POST `/api/exhibitions` | Filters/form -> exhibitions/new exhibition | Perm/role exhibition access | Exhibitions |
| GET/PATCH/DELETE `/api/exhibitions/{id}` | Detail/update/allowed delete -> record/no content | Exhibition access; booking rules | Exhibition detail |
| POST `/api/exhibitions/{id}/cancel|archive|restore` | Action -> transitioned exhibition | Exhibition update | Exhibition detail |
| POST `/api/exhibitions/{id}/exhibitors|registrations` | Registration payload -> subrecord | Exhibition update; cancelled blocked | Exhibition detail |
| POST `/api/exhibitions/{id}/attachments`; GET `.../download` | Brochure/floor-plan upload/download | Exhibition access | Exhibition detail |
| GET `/api/booths/options`; GET/POST `/api/booths` | Options/filters/form -> inventory | Booth read/create | Booths & Stalls |
| POST `/api/booths/generate` | Inventory-generation payload -> created booths | Booth create | Booths & Stalls |
| GET/PATCH/DELETE `/api/booths/{id}` | Detail/update/delete -> booth/no content | Booth access; confirmed restrictions | Booth detail |
| POST `/api/booths/{id}/reserve|cancel|reassign|archive|restore` | Business action -> transitioned booth/booking | Booth update | Booth detail |
| POST `/api/booths/merge`; POST `/api/booths/{id}/split` | Selected adjacent booths/split dimensions -> new inventory | Booth update; validation/approval rules | Booth layout/table |
| POST `/api/booths/{id}/attachments`; GET/DELETE `.../{attachment_id}` | Upload/download/remove media/floor plans | Booth access | Booth detail |

### Designs and design tasks

| Endpoint(s) | Purpose / input -> output | Access | Screen |
|---|---|---|---|
| GET `/api/designs/options|dashboard`; GET `/api/designs` | Options/KPIs/filters -> role-scoped design data | Role Sales/Design/Manager/Admin | Design workspace |
| POST `/api/designs/from-lead/{lead_id}` | Eligible lead -> Design Request | Sales/Manager | Lead workflow |
| GET `/api/designs/{id}` | Request, brief, stages, versions, tasks, feedback -> detail | Design access | Design request modal |
| PUT `/api/designs/{id}/brief`; POST `.../assign` | Structured brief/assignee+deadline -> updated request | Primary/authorized users | Design request |
| POST `/api/designs/{id}/versions` | Multipart files + version/type -> preserved Design Version | Design Team | Design versions |
| GET `/api/designs/versions/{id}/file`; DELETE `/api/designs/versions/{id}` | Preview/download/delete eligible version | Design access | Design versions |
| POST `/api/designs/{id}/internal-review` | Review action -> stage transition; requires accepted tasks | Primary designer | Design request |
| POST `/api/designs/{id}/send-client` | Selected version -> combined review PDF, email + secure link, Client Review | Primary designer | Design request |
| POST `/api/designs/{id}/feedback|approve` | Internal legacy workflow action -> updated request | Authorized Design users | Design request services |
| POST `/api/designs/{id}/tasks` | Task type/assignee/deadline -> subtask | Primary designer | Design request |
| PUT `/api/designs/{id}/tasks/{task_id}` | Status/notes -> submitted/resubmitted task | Assigned designer | My Design Tasks |
| POST `.../tasks/{task_id}/review` | Accept/request changes + feedback -> reviewed task | Primary designer | Design request |
| POST `.../tasks/{task_id}/files`; GET/DELETE task file endpoints | Multipart deliverables -> linked documents; preview/remove | Assignee upload; scoped read/delete | Design task/request |
| GET `/api/design-review/{token}` and `/file` | Token -> client review HTML/file | Public token | Client-facing review page |
| POST `/api/design-review/{token}/respond|approve|request-changes|reject` | Decision + comments -> Design/Lead/Client transition | Public token, single-use | Client-facing review page |

### Quotations, invoices, and payments

| Endpoint(s) | Purpose / input -> output | Access | Screen |
|---|---|---|---|
| GET `/api/quotations/options`; GET/POST `/api/quotations` | Options/filters or Booth/Design quote payload -> lists/new Draft | Quotation roles; scoped | Quotations |
| GET/PATCH/DELETE `/api/quotations/{id}` | Detail/update/delete -> quote/no content | Quotation access; delete Draft only | Quote modal/table |
| POST `/api/quotations/{id}/attachments`; GET `.../{attachment_id}` | Additional upload or attached approved design -> file | Quotation access | Quote form/detail |
| POST `/api/quotations/{id}/duplicate|submit|approve|reject|send|negotiate|accept` | Action payload -> status/history; send uses SMTP; accept creates invoice | Role/permission depends on action | Quotation workflow |
| GET `/api/quotations/{id}/pdf|print` | Quote -> branded PDF | Quotation read | Quote actions |
| GET/POST `/api/quotation-response/{token}[/{decision}]` | Review page / accept-reject -> quote transition and invoice | Public token | Client quotation page |
| GET `/api/invoices/options`; GET/POST `/api/invoices` | Options/filters or invoice payload -> invoices/new Draft | Invoice roles; scoped | Invoices |
| POST `/api/invoices/from-quotation/{quote_id}` | Accepted quote -> invoice (idempotent) | Finance/Admin | Invoice workflow |
| GET/PUT/DELETE `/api/invoices/{id}` | Detail/edit/delete -> invoice/no content | Invoice roles; state rules | Invoice modal |
| POST `/api/invoices/{id}/generate|send` | Generate dates/PDF or intentional email -> status | Finance/Admin | Invoice actions |
| POST `/api/invoices/{id}/payments`; POST `.../{payment_id}/refund` | Amount/method/date or refund -> balance/status/receipt | Finance/Admin | Invoice payment |
| GET `/api/invoices/{id}/pdf`; GET `.../receipts/{payment_id}/pdf` | Branded invoice/receipt file | Invoice read | Invoice actions |
| GET/POST `/api/payments` | Invoice filter/payment payload -> payment records/result | Perm `payments.read/create` | Finance/payment integrations |

### Tasks, documents, notifications, and communications

| Endpoint(s) | Purpose / input -> output | Access | Screen |
|---|---|---|---|
| GET `/api/tasks/options`; GET/POST `/api/tasks`; GET/PUT `/api/tasks/{id}` | Options/filters/form -> tasks/detail/update | Task permissions and assignment scope | Tasks & Calendar |
| POST `/api/tasks/{id}/complete|reopen|reschedule`; GET `/api/tasks/calendar.ics` | Action/date -> task; calendar file | Task access | Tasks & Calendar |
| GET `/api/documents/options`; GET/POST `/api/documents` | Options/search/multipart -> document library/new record | Document permissions | Documents |
| GET `/api/documents/{id}`; POST `.../versions`; GET `.../download|preview`; POST `.../archive|restore` | Document/version/actions -> detail/file/state | Document permissions | Documents |
| GET `/api/notifications`; POST `/{id}/read`; POST `/read-all` | Filters/actions -> notifications/unread state | Auth, own records | Notification Center |
| GET/PUT `/api/notifications/preferences` | Preference form -> current preferences | Auth | Notification settings |
| GET `/api/communications/options`; GET/POST `/api/communications` | Options/filters/message payload -> queue record | Explicit communication roles | Communications |
| POST `/api/communications/{id}/send|cancel` | Queue/cancel -> communication state | Communication roles | Communications |
| GET/POST `/api/communications/webhooks/whatsapp` | Meta challenge/status payload -> verification/status update | Meta verify token/signature controls | Meta webhook |
| GET `/api/shared-documents/{token}` | Secure token -> document | Public token | Email/WhatsApp recipient |

### Reports, KPIs, governance, and settings

| Endpoint(s) | Purpose / input -> output | Access | Screen |
|---|---|---|---|
| GET `/api/dashboard/summary` | Date/exhibition filters -> manager dashboard summaries/charts | Dashboard read | Team Performance |
| GET `/api/dashboard/kpis|kpi-options`; POST `/sales-targets` | Role filters/options/target -> live KPIs/options/target | Dashboard read/update | Business KPIs |
| GET `/api/reports/catalog|filter-options`; POST `/run` | Role catalog/filters/report request -> live report | Report roles; data scoped | Reports & Analytics |
| POST `/api/reports/export/{format}`; GET `/history`; GET `/history/{id}/download` | Report+format/history -> branded file/history | Report export/read | Reports & Analytics |
| GET/POST `/api/reports/schedules`; PATCH `/{id}/{pause|resume|disable}`; DELETE `/{id}` | Schedule payload/action -> schedule state/no content | Managers/Admin per report rules | Scheduled reports |
| GET `/api/finance/reports`; GET `/api/admin/dashboard` | Finance/admin aggregates -> summary | Corresponding role | Legacy aggregate consumers |
| GET `/api/admin/permissions|roles/access`; PUT `/api/admin/roles/{id}/permissions` | RBAC catalog/change -> access matrix | Roles read/update | Roles & Permissions |
| GET `/api/admin/audit`; GET `/audit-export`; DELETE `/audit/{id}` | Human-readable audit/filter/export; delete always rejected | Audit read; export Administrator | Audit Trail |
| GET `/api/public/branding` | Safe company branding/runtime UI values -> branding | Public | All shells/exports |
| POST `/api/admin/branding/logo` | Image -> stored logo metadata | Administrator | Settings |
| GET `/api/admin/settings`; PUT `/api/admin/settings/{key}` | Masked settings/value -> saved configuration | Administrator | Settings |
| GET/POST/DELETE `/api/admin/lookups[/{id}]` | Category/display-name -> lookup values | Administrator | Settings |
| GET/POST/PUT `/api/admin/templates[/{id}]` | Type/name/subject/body -> template | Administrator | Settings |
| GET/POST `/api/admin/backups`; POST `/{id}/restore` | History/create/confirmation -> backup/restore result | Administrator | Settings |
| GET `/api/admin/system-health` | DB/storage/worker status -> health summary | Administrator | Settings |

## 7. Important workflows and transitions

### Design Client

1. Sales Executive creates a Lead; the backend always assigns the creator.
2. Lead moves through Lead Created -> Assigned -> Initial Contact -> Meeting.
3. Sales creates the Design Request. A primary designer owns it and can delegate typed subtasks.
4. Assignees upload files and submit. The primary designer accepts or requests changes with feedback. Internal Review is blocked until required tasks are accepted.
5. `Send for Client Review` combines accepted PDFs/images in defined order, preserves originals, creates a single-use secure token, intentionally sends one email with the combined PDF/link, and moves the Lead to Client Review.
6. Client Approve -> Design Approved, Design Request Completed, Lead Converted, and Design Client created/updated. Request Changes -> Revision while preserving prior versions and feedback. Reject -> Design rejected and Lead Lost.
7. Sales creates a Design Quotation from the approved Lead/Design; the correct approved design is snapshotted as an attachment. Draft -> Pending Approval -> Approved -> Sent -> Negotiation (requires details/follow-up) -> Accepted -> Converted.
8. Acceptance generates an Invoice automatically. Finance generates/sends it and records partial/full payments. Full payment closes the Design Client and originating Lead.

### Booth Client

Sales Manager/Executive creates a Booth Client directly. Available booth -> Reserved (with expiry) -> quotation/Payment Pending -> Confirmed after the finance workflow -> Occupied at exhibition start -> Completed at exhibition completion. Cancellation/expiry returns inventory to Available. Booth quote acceptance generates an invoice; payment and exhibition events drive the remaining status, not a manual lifecycle dropdown.

### Notifications and communications

Internal assignments, approvals, task changes, and status events create in-app notifications only. Email is sent only for explicit client/user communication (Design Review, Send Quotation, Send Invoice, password reset, and explicitly enabled essential reminders). WhatsApp messages are created Queued, submitted to Meta, and become Sent/Delivered/Read or Failed only from the Cloud API/webhook result.

### Reports and scheduled work

Reports query current role-scoped CRM tables each run and support filters/exports. Schedules can be paused, resumed, disabled, or deleted; deleted schedules cannot run. Runtime jobs run every minute, while dashboards/reports use their defined polling/five-minute refresh behavior.

## 8. File upload, preview, and storage

Multipart endpoints validate type/size, sanitize names, store under `APP_DATA_DIR`, and save metadata/ownership in the database. Protected previews/downloads re-check role and record scope. Public client review and shared-document files require hashed expiring tokens. Design task originals remain separate; the review package uses `PyPDF2` and Pillow to merge ordered PDFs/images into a normal PDF. Generated quotation, invoice, receipt, report, and calendar files are streamed as responses. Production must use persistent shared storage (or replace the filesystem adapter with object storage) because database rows reference stored paths.

## 9. Environment configuration

Use `backend/.env.example` and `frontend/.env.example` locally; staging/production examples are provided beside them.

Core backend variables: `APP_ENV`, `DATABASE_URL`, `SECRET_KEY`, `SETTINGS_ENCRYPTION_KEY`, `INITIAL_ADMIN_PASSWORD`, `APP_DATA_DIR`, `PUBLIC_API_URL`, `PUBLIC_APP_URL`, `CORS_ALLOWED_ORIGINS`, `APP_TIME_ZONE`, `RUN_STARTUP_SCHEMA_COMPATIBILITY`, access/refresh/reset expiry and rate-limit values, upload limits, SMTP (`SMTP_HOST`, port, username/password/from, TLS/SSL), Meta WhatsApp (`WHATSAPP_PHONE_NUMBER_ID`, access token, Graph version, verify token, default country code), and backup/runtime controls. `PUBLIC_APP_URL` is the single base origin for client-facing review and acceptance links; development may use `http://localhost:8000`, while staging and production require public HTTPS.

Frontend variables: `VITE_API_BASE_URL` and the environment-appropriate public application URL settings. Production/staging validation rejects missing secrets, non-PostgreSQL databases, localhost public URLs, and unsafe default credentials.

## 10. Migrations and data transfer

- Alembic config: `backend/alembic.ini`.
- Revisions: `20260830_0001` is the baseline current schema; `20260901_0002` widens quotation delivery status for existing delivery error text.
- Apply: `cd backend && alembic upgrade head` with `DATABASE_URL` set.
- New database: create an empty PostgreSQL database, run Alembic to head, then seed only the required initial admin/RBAC data through normal startup.
- Existing data: `scripts/migrate_database.py --source <url> --target <url>` copies inside one transaction, preserves explicit primary keys, verifies every table count and every reflected foreign key, resets PostgreSQL sequences, and rolls back on any mismatch.

The migration utility intentionally refuses invalid source relationships. Repair or archive invalid legacy references before production migration; never disable verification to force a copy.

## 11. Integrations

- SMTP: settings may come from encrypted Admin Settings with environment fallback. Only intentional deliveries call the email service; PDF attachments are built by the owning module.
- WhatsApp Cloud API: outbound text/document messages use the configured phone-number ID and access token. Document binaries are uploaded to Meta first and sent by media ID. The webhook verification token handles subscription challenge; webhook statuses are the delivery source of truth. Free-form text requires the active 24-hour customer-service window.
- Calendar: authenticated task export produces an `.ics` file.
- PDF/image: PyPDF2 and Pillow support generated/combined documents and browser previews.

## 12. Verification commands

```bash
# Backend test suite (repository uses unittest)
cd backend
./.venv/bin/python -m unittest discover -s tests -v

# Frontend production build
cd frontend
npm run build

# Fresh PostgreSQL schema
cd backend
DATABASE_URL=postgresql+psycopg2://... alembic upgrade head
DATABASE_URL=postgresql+psycopg2://... alembic current

# Verified data transfer
./.venv/bin/python scripts/migrate_database.py \
  --source sqlite:////absolute/source.db \
  --target postgresql+psycopg2://... \
  --execute
```

### Verification snapshot — 1 September 2026

- A fresh migration into an empty PostgreSQL database completed successfully at Alembic revision `20260901_0002 (head)`.
- The isolated SQLite-to-PostgreSQL migration rehearsal copied 69 tables and 4,271 rows. Source and target row counts matched for every table, the reflected foreign-key checks passed, and representative Lead/User, Design/Lead, Quotation/Client, Invoice/Client, Payment/Invoice, and Booking/Client/Booth relationships remained intact.
- The source database checksum was identical immediately before and after running the migration utility, confirming that the utility did not modify its source.
- The current local SQLite database contains seven pre-existing `booth_bookings` rows whose booth references no longer exist. The migration preflight correctly blocks that invalid source state; those legacy references must be reconciled before migrating the live local database.
- The backend `unittest` suite passed all 40 tests. Non-failing warnings remain for legacy `datetime.utcnow()` calls and SQLite resource cleanup.
- The frontend Vite production build passed. Vite reports a non-failing large-chunk optimization warning.
