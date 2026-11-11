# Globesctive CRM — Client deployment and account-access checklist


## What is required

| Service | Required? | Why it is needed | Client owner |
| --- | --- | --- | --- |
| GitHub | Yes | Hosts source code and triggers deployments | Client IT / product owner |
| Render | Yes | Hosts the web API, worker process and PostgreSQL database | Client IT / finance |
| Domain and DNS provider | Yes for production | Public CRM URL, HTTPS and callback links | Client IT / domain owner |
| Backblaze B2 | Yes | Private storage for uploaded briefs, documents, designs and attachments | Client IT / data owner |
| Email provider: Google Workspace/Gmail or Microsoft 365 | Yes | Sends CRM emails, review links, quotations, invoices and notifications | Client mail administrator |
| Google AI Studio / Google Cloud | Required for AI Budget Estimator | Provides the server-side Gemini API key and quota/billing ownership | Client Google Cloud owner |
| Meta Business / WhatsApp Business Platform | Optional, required only for WhatsApp messaging | Sends WhatsApp notifications and receives delivery/webhook events | Client Meta Business admin |

No customer data, API key, email password or WhatsApp token should be owned by an individual developer’s personal account.

## 1. Access model and secure sharing

1. Create or use organisation-owned accounts under the client’s company email domain.
2. Enable multi-factor authentication (MFA) for all owners and administrators.
3. Invite the implementation team using individual accounts; do not share a common login.
4. Give the minimum access necessary. Remove implementation-team access after launch or convert it to an agreed support role.
5. Record a client-side owner, billing owner and technical administrator for each service.
6. Keep production and staging separate where the platform allows it. Never test with real customer data in a personal developer account.

Suggested minimum access:

| Platform | Recommended client action |
| --- | --- |
| GitHub | Create a client organisation/repository and invite the implementation team as collaborators or a team with repository write access. Keep at least two client organisation owners. |
| Render | Create a client workspace; invite the implementation team as developers/admins for the deployment period. Client retains owner and billing roles. |
| Google Cloud / AI Studio | Client creates the project and either creates the key themselves or grants the implementation lead access to configure the project. |
| Meta | Client’s Meta Business admin adds the implementation lead to the required Business Portfolio, WhatsApp Business Account and Meta app. |
| Backblaze | Client creates a dedicated bucket and a scoped application key; implementation team receives only the scoped key or access to configure it. |
| Domain/DNS | Client adds the implementation lead as DNS manager, or makes the exact DNS records supplied by Render. Do not transfer domain ownership. |

## 2. GitHub repository

### Client steps

1. Create a private GitHub organisation or use the client’s existing organisation.
2. Create a private repository for this CRM, or transfer the agreed repository into the client organisation.
3. Invite the implementation lead/team with write access. Keep branch protection and at least one client owner.
4. Connect this repository to the client’s Render workspace for automated deployments.
5. Ensure that `.env`, database dumps, API keys and exported customer files are never committed to GitHub.

### Information/access to provide

- Repository URL.
- Named collaborator/team invitation, not a GitHub password.
- Confirmation of the deployment branch (normally `main`).

## 3. Render hosting, PostgreSQL and deployment

### Client steps

1. Create a Render workspace under the client’s billing account.
2. Create a managed PostgreSQL database in the same Render workspace and region as the CRM service.
3. Create two processes from the client GitHub repository:
   - **Web service** — serves the API and compiled frontend.
   - **Background worker** — processes scheduled notifications, communications, reports and reservation expiry.
4. Use the repository’s process definitions as the deployment reference:

   ```text
   Release: cd backend && alembic -c alembic.ini upgrade head
   Web:     cd backend && uvicorn main:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"
   Worker:  cd backend && python -m app.background_worker
   ```

5. Use the **internal PostgreSQL connection string** for the Render web service and worker. Use the external URL only from a local machine/approved migration host, with TLS enabled.
6. Configure database backups/retention in Render and confirm who receives backup-failure or billing alerts.
7. Provide the public Render URL initially. A custom client domain can be connected after the first healthy deployment.

Render services and the database should be in the same region. Render’s internal connection string avoids public-database traffic and should be used by the deployed application. See Render’s [connection-string guidance](https://render.com/tutorials/postgres-on-render/connection-strings).

### Required production environment variables

Set these in Render’s service environment settings; do not put their real values in Git.

| Variable | Value/source |
| --- | --- |
| `APP_ENV` | `production` |
| `DATABASE_URL` | Render PostgreSQL **internal** connection string |
| `PUBLIC_APP_URL` | `https://crm.client-domain.com` |
| `PUBLIC_API_URL` | Public HTTPS API origin; normally the same CRM domain for this deployment |
| `CORS_ALLOWED_ORIGINS` | Exact public frontend origin, e.g. `https://crm.client-domain.com` |
| `SECRET_KEY` | A new random secret of at least 32 bytes; generate once and retain securely |
| `SETTINGS_ENCRYPTION_KEY` | A different new random secret, stored securely |
| `INITIAL_ADMIN_PASSWORD` | Strong one-time password; change immediately after first login |
| `RUN_STARTUP_SCHEMA_COMPATIBILITY` | `false` |
| `RUN_IN_PROCESS_BACKGROUND_WORKER` | `false` |
| `SERVE_FRONTEND` | `true` |
| `APP_TIME_ZONE` | Client timezone, for example `Asia/Kolkata` |
| `ENFORCE_HTTPS` | `true` |
| `BACKGROUND_JOB_INTERVAL_SECONDS` | `60` unless an agreed different schedule is needed |
| `BACKGROUND_WORKER_LOCK_KEY` | A stable integer, for example `17012026`; use the same value in web/worker configuration |

### Database migration and data transfer

For a new empty production database, the release command applies the Alembic schema. To move the current local CRM data, follow [MIGRATIONS.md](MIGRATIONS.md) with the project’s guarded migration script. Run preflight first, then execute only after a verified local backup and a planned write-free window.

The data migration copies SQL data only. Uploaded files must be present in the production Backblaze B2 bucket before cutover.

## 4. Domain, DNS and HTTPS

### Client steps

1. Select the production hostname, for example `crm.client-domain.com`.
2. In Render, add the custom domain to the web service.
3. Add the DNS record Render supplies (usually a CNAME) at the client’s DNS provider.
4. Wait for Render to issue/validate TLS, then confirm `https://crm.client-domain.com/health` responds successfully.
5. Use this exact HTTPS origin for `PUBLIC_APP_URL`, `PUBLIC_API_URL` and `CORS_ALLOWED_ORIGINS`.

The public URL must be final before Meta webhook verification and production email action-link testing.

## 5. Backblaze B2 private file storage

The CRM stores uploaded documents, client briefs, designs and attachments in a private Backblaze B2 bucket using its S3-compatible API.

### Client steps

1. Create or use a Backblaze account owned by the client organisation and enable B2 Cloud Storage.
2. Create a **private** bucket, for example `client-crm-private`.
3. Create a dedicated **scoped application key** restricted to this bucket and, if desired, the `crm/production/` prefix.
4. Grant the key the least permissions required by the application: list bucket names (if bucket-restricted), read files, write files and delete files. Do not use the master application key.
5. Copy the S3 endpoint for the bucket region, application key ID and application key when creating the key. The application key value is shown only once.

### Render variables

| Variable | Value/source |
| --- | --- |
| `FILE_STORAGE_BACKEND` | `b2` |
| `B2_BUCKET_NAME` | Client’s private B2 bucket name |
| `B2_ENDPOINT_URL` | Regional S3 endpoint, e.g. `https://s3.us-west-004.backblazeb2.com` |
| `B2_REGION` | Endpoint region, e.g. `us-west-004` |
| `B2_KEY_ID` | S3-compatible B2 **Application Key ID**, not the Account ID |
| `B2_APPLICATION_KEY` | Scoped B2 Application Key secret |
| `B2_KEY_PREFIX` | `crm/production` |

Backblaze recommends a scoped application key for production; its S3-compatible key ID and application key map to access-key/secret-key credentials. [Backblaze setup guide](https://www.backblaze.com/docs/en/cloud-storage-get-started-with-a-backblaze-integration) and [key-permission reference](https://www.backblaze.com/docs/cloud-storage-s3-compatible-app-keys).

## 6. Google Gemini API — AI Budget Estimator

Gemini is used on the server for Budget Estimator recommendations and clarification questions. It does **not** replace the deterministic rate-card cost calculation. The API key must never be exposed in the frontend or sent to a salesperson/client.

### Client steps

1. Sign in with the client’s Google account at [Google AI Studio](https://aistudio.google.com/).
2. Create or select a client-owned Google Cloud project. Configure billing/quota if the selected model or expected usage requires it.
3. Create a new Gemini API key in AI Studio. Prefer a current **auth/restricted key** and restrict it to Gemini API usage.
4. Record a client technical owner who can review usage, quotas and billing.
5. Either let the client enter the key directly in Render, or share it with the implementation team through the approved password manager only.

### Render variables

| Variable | Value |
| --- | --- |
| `GEMINI_API_KEY` | Client-owned restricted/auth Gemini API key |
| `GEMINI_MODEL` | `gemini-2.5-flash-lite` by default; change only after confirming the model is available for the client project/region/tier |
| `GEMINI_API_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta` |

Google’s current guidance is to create/manage Gemini keys in AI Studio and restrict keys to Gemini API use. [Gemini API key guidance](https://ai.google.dev/gemini-api/docs/api-key) and [Gemini pricing/availability](https://ai.google.dev/gemini-api/docs/pricing).

## 7. Outbound email — Google Workspace/Gmail or Microsoft 365

The CRM’s production mailer sends through the **Gmail API** or **Microsoft Graph API over HTTPS**. Although older environment-template labels include `SMTP_*`, a Gmail/Outlook password or basic SMTP login is **not** the supported production setup. Use OAuth and a dedicated client-owned sending mailbox.

### Recommended approach: Google Workspace / Gmail

1. Choose a dedicated sender mailbox, for example `crm@client-domain.com`; do not use an employee’s personal mailbox.
2. In the client Google Cloud project, enable the Gmail API.
3. Configure the OAuth consent screen for the client organisation and add the required authorised users/test users while testing.
4. Create an OAuth 2.0 **Web application** client ID.
5. The implementation team completes a one-time secure OAuth consent flow for the sending mailbox with offline access and Gmail send permission, then stores the resulting refresh token only in Render.
6. Client mail administrator approves the application/scopes if Google Workspace policy requires it.
7. Send a real test message after deployment and confirm the sender, reply handling and email action link.

### Gmail Render variables

| Variable | Value |
| --- | --- |
| `EMAIL_API_PROVIDER` | `gmail` |
| `EMAIL_FROM_EMAIL` | Dedicated authorised sender mailbox |
| `EMAIL_OAUTH_CLIENT_ID` | OAuth client ID |
| `EMAIL_OAUTH_CLIENT_SECRET` | OAuth client secret |
| `EMAIL_OAUTH_REFRESH_TOKEN` | Long-lived server-side refresh token for the sender mailbox |
| `EMAIL_API_ACCESS_TOKEN` | Optional emergency short-lived token; do not rely on it instead of a refresh token |
| `SMTP_REQUIRED` | `true` |

The Google server-side OAuth flow returns an access token and refresh token after a user grants consent. [Google Gmail server-side authorization](https://developers.google.com/workspace/gmail/api/auth/web-server).

### Microsoft 365 alternative

1. Choose a dedicated Microsoft 365 sending mailbox.
2. In the client’s Microsoft Entra ID tenant, register an application.
3. Configure the supported redirect URI with the implementation team.
4. Grant/approve delegated Microsoft Graph `Mail.Send` and offline access for the sender account according to client policy.
5. Complete the one-time OAuth flow and securely configure client ID, client secret, refresh token, tenant ID and sender address in Render.

Set `EMAIL_API_PROVIDER=microsoft` and `EMAIL_MICROSOFT_TENANT_ID=<client-tenant-id>` in addition to the shared OAuth variables.

## 8. Meta WhatsApp Cloud API (optional)

Only complete this section if CRM users need to send WhatsApp messages. WhatsApp is optional; it does not block CRM login, dashboard, sales, files or email features.

### Client prerequisites

- Client-owned Meta Business Portfolio (Business Manager).
- Client-owned WhatsApp Business Account (WABA).
- A business phone number that the client controls and can verify by SMS/voice.
- A Meta developer app with the WhatsApp product added.
- A business administrator available to complete any Meta business verification requested by Meta.
- Decision on the production sending number. Do not use a developer’s personal number.

### Client steps

1. In the client Meta Business Portfolio, create or select the WhatsApp Business Account.
2. Create a Meta developer app under the client organisation and add the WhatsApp product.
3. Add and verify the production business phone number. Confirm whether an existing WhatsApp Business App number needs a migration/coexistence path before changing it.
4. Create a system user and generate a production access token with only the permissions required for WhatsApp messaging. Prefer a long-lived/system-user token; do not use a temporary dashboard test token for production.
5. In WhatsApp Manager, create and submit the required message template(s) for approval. Record the exact approved template name and language, e.g. `en_US`.
6. After the CRM public HTTPS domain is live, configure the webhook callback:

   ```text
   https://crm.client-domain.com/api/communications/webhooks/whatsapp
   ```

7. Set the webhook verify token to the same secret stored in Render. Subscribe to the WhatsApp message events needed for statuses/inbound updates.
8. Give the implementation team named access to the Meta app/WABA, or enter the secrets directly in Render.
9. Send a controlled message to an approved test recipient, then test a production recipient only after the app/number is live and templates are approved.

### Render variables

| Variable | Value/source |
| --- | --- |
| `WHATSAPP_PHONE_NUMBER_ID` | Meta WhatsApp phone-number ID |
| `WHATSAPP_ACCESS_TOKEN` | Production system-user access token |
| `WHATSAPP_GRAPH_VERSION` | Meta Graph version selected for the deployment, currently `v25.0` in the application template |
| `WHATSAPP_DEFAULT_COUNTRY_CODE` | Default dialling code without `+`, e.g. `91` |
| `WHATSAPP_WEBHOOK_VERIFY_TOKEN` | Newly generated random secret, shared between Meta webhook setup and Render |
| `WHATSAPP_APP_SECRET` | Meta app secret, used to validate webhook signatures |
| `WHATSAPP_TEMPLATE_NAME` | Exact approved WhatsApp template name |
| `WHATSAPP_TEMPLATE_LANGUAGE` | Exact approved language code, e.g. `en_US` |
| `WHATSAPP_TEMPLATE_INCLUDE_BODY` | `false` unless the approved template design requires the CRM body text |

Meta’s Cloud API requires a business portfolio, WhatsApp Business Account and business phone number; its official Cloud API overview is linked from the [Meta WhatsApp Cloud API collection](https://www.postman.com/meta/whatsapp-business-platform/documentation/wlk6lh4/whatsapp-cloud-api). Test-mode recipients and unapproved templates cannot be used as a substitute for a live production setup.

## 9. Client information needed before go-live

| Item | Client decision/information needed |
| --- | --- |
| Branding | Product name, logo, preferred sender/display name and brand colours if changes are required |
| Production domain | Final hostname and DNS owner |
| Admin | Initial administrator name, work email and secure first-login procedure |
| Timezone | Business timezone for dates, scheduled jobs and reports |
| Email | Dedicated sender mailbox and mail administrator |
| WhatsApp | Whether it is required, final sending number and approved templates |
| Data retention | File/document retention, backup retention and offboarding requirements |
| Support | Named business contact, technical contact and escalation route |

## 10. Go-live verification checklist

The implementation team and client should complete this together after secrets are configured:

- [ ] Render web service and background worker are healthy.
- [ ] `alembic current` reports `20260927_0005 (head)`.
- [ ] `https://crm.client-domain.com/health` succeeds over HTTPS.
- [ ] The initial admin can log in and must change the temporary password.
- [ ] A Sales Manager and Sales Executive can access their permitted dashboards only.
- [ ] One document can upload to and download from the private B2 bucket.
- [ ] Gemini Budget Estimator returns an AI-assisted summary and deterministic cost calculation remains within the configured rules.
- [ ] A controlled production email sends and its action/review link opens correctly outside the corporate network.
- [ ] If WhatsApp is enabled: webhook verifies, approved template sends, and delivery status is received.
- [ ] PostgreSQL backup/retention and a restore procedure are confirmed.
- [ ] Client retains owner access to GitHub, Render, domain/DNS, Google, Meta and Backblaze.
- [ ] Implementation-team temporary elevated access is reduced to the agreed support level.

## 11. What the client should share with the implementation team

Share access/values through the approved secure channel only:

1. Named invitations to GitHub, Render, Google Cloud/AI Studio, Meta Business and Backblaze B2.
2. Production domain/DNS access or confirmation that the client will create supplied DNS records.
3. Render environment-variable entry access, **or** the individual secret values in a password manager.
4. Sender mailbox availability and an appointment with the Google/Microsoft administrator for OAuth consent.
5. Confirmation that WhatsApp is in scope, plus a Meta administrator for onboarding and template approval.

Never share: account master passwords, personal recovery codes, permanent broad administrator credentials, unencrypted database exports, or production API keys in source control.
