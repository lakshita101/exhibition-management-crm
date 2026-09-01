# Globesctive CRM setup

These steps run the complete CRM locally on a new macOS, Linux, or Windows device. Local development uses a Vite proxy to connect the browser to the backend; production uses same-origin relative API routes behind a reverse proxy.

## 1. Install prerequisites

Install:

- Git
- Python 3.11 or 3.12
- Node.js 22 LTS with npm

Confirm the installations:

```bash
git --version
python3 --version
node --version
npm --version
```

On Windows PowerShell, use `python` instead of `python3` if that is the command provided by your Python installation.

## 2. Download the project

```bash
git clone https://github.com/lakshita101/globlesective-pro-login-page.git
cd globlesective-pro-login-page
git checkout main
git pull origin main
```

## 3. Configure and install the backend

### macOS or Linux

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
cp .env.example .env
```

### Windows PowerShell

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Open `backend/.env` and replace both security placeholders with different random values. Generate each value with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

For a basic local installation, keep:

```env
PUBLIC_API_URL=http://localhost:8000
PUBLIC_APP_URL=http://localhost:8000
CORS_ALLOWED_ORIGINS=http://localhost:5173
APP_ENV=development
APP_DATA_DIR=.
DATABASE_URL=sqlite:///./auth_app.db
ACCESS_TOKEN_EXPIRE_MINUTES=60
ENFORCE_HTTPS=false
RUN_STARTUP_SCHEMA_COMPATIBILITY=true
```

`PUBLIC_APP_URL` is the one source for every client-facing Approve, Reject,
Request Changes, and Accept link. Keep it at `http://localhost:8000` for local
email testing on the same computer. In staging or production, set it once to
the deployed public application origin, such as `https://crm.yourcompany.com`;
all links then change without code edits. `PUBLIC_API_URL` identifies the
browser-facing backend and is also `http://localhost:8000` locally. Both values
must be public HTTPS origins in staging and production.

Staging and production configuration templates are included as `backend/.env.staging.example` and `backend/.env.production.example`. Those environments require PostgreSQL, public HTTPS URLs, separate secrets, durable storage, and `RUN_STARTUP_SCHEMA_COMPATIBILITY=false`. Apply the database migration before starting the API. See [MIGRATIONS.md](MIGRATIONS.md) for the safe migration and cutover procedure.

SMTP and WhatsApp values are optional for local testing. Email and WhatsApp delivery will not work until valid provider credentials are supplied.

### Email (SMTP) configuration

Email is used for intentional client-facing actions such as sending quotations, invoices, design-review links, reminders, and meeting invitations. Add the SMTP credentials supplied by your email provider:

```env
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USERNAME=mailer@example.com
SMTP_PASSWORD=replace-with-an-app-password
SMTP_FROM_EMAIL=mailer@example.com
SMTP_USE_TLS=true
SMTP_USE_SSL=false
```

- Port `587` normally uses TLS (`SMTP_USE_TLS=true`, `SMTP_USE_SSL=false`).
- Port `465` normally uses SSL (`SMTP_USE_TLS=false`, `SMTP_USE_SSL=true`).
- For Gmail or Microsoft accounts with multi-factor authentication, use an app password or the provider's supported SMTP credential rather than the normal account password.
- `SMTP_FROM_EMAIL` must be an address the SMTP account is permitted to send from.
- Admin values saved in **Settings → Integrations** override the SMTP host, port, username, and password from `.env`. The sender address and TLS/SSL mode still come from `.env`.
- Restart the backend after changing `.env`. Settings changed in the CRM are loaded at runtime and do not require a backend restart.

Test email by sending a quotation or design for client review to an address you control. Confirm receipt, PDF attachment, secure review link, and the sender shown by the receiving mailbox. For production, configure SPF, DKIM, and DMARC for the sending domain and monitor provider rejection/bounce logs.

### WhatsApp Cloud API configuration

The CRM uses Meta's WhatsApp Cloud API. In Meta for Developers, create or select a Business app, add the WhatsApp product, and connect a WhatsApp Business phone number. Obtain the following values from **WhatsApp → API Setup** and the app settings:

```env
WHATSAPP_PHONE_NUMBER_ID=your-meta-phone-number-id
WHATSAPP_ACCESS_TOKEN=your-long-lived-system-user-token
WHATSAPP_API_URL=
WHATSAPP_GRAPH_VERSION=v25.0
WHATSAPP_DEFAULT_COUNTRY_CODE=91
WHATSAPP_WEBHOOK_VERIFY_TOKEN=replace-with-a-random-secret
WHATSAPP_APP_SECRET=your-meta-app-secret
PUBLIC_API_URL=https://api.crm.yourcompany.com
PUBLIC_APP_URL=https://crm.yourcompany.com
```

The identifiers are different:

- **Phone Number ID** identifies the sending WhatsApp number and is the value this CRM needs in `WHATSAPP_PHONE_NUMBER_ID`.
- **WhatsApp Business Account ID (WABA ID)** identifies the overall WhatsApp business account. It is used in Meta administration and template management, but it is not entered in the CRM's Phone Number ID field.
- **Business Manager/Portfolio ID** identifies the Meta business portfolio and is also not the Phone Number ID.

For production, create a Meta System User token with access to the connected WhatsApp Business Account and the required WhatsApp messaging permissions. Do not deploy the temporary token from the API Setup page. Store tokens only in backend secrets or encrypted Admin Settings—never in frontend code or Git.

The default country code is applied only when a user enters a 10-digit local number. The safest input is the complete international number in E.164 form, using digits only (for example `919876543210`). Do not include a leading `+`, spaces, or a domestic trunk prefix.

#### Webhook and delivery tracking

Meta must be able to reach the backend over public HTTPS. `localhost`, a private LAN address, and an HTTP-only URL cannot receive Meta webhooks.

1. Deploy the backend behind your organization-controlled public HTTPS domain and set `PUBLIC_API_URL` to that API origin. Set `PUBLIC_APP_URL` to the public application origin used in client action emails. Temporary tunnels are not supported for production links or webhooks.
2. In the Meta app's WhatsApp webhook configuration, use:

   ```text
   Callback URL: https://api.crm.yourcompany.com/api/communications/webhooks/whatsapp
   Verify token: the exact WHATSAPP_WEBHOOK_VERIFY_TOKEN value
   ```

3. Subscribe the WhatsApp Business Account to the `messages` webhook field.
4. Set `WHATSAPP_APP_SECRET` so the CRM verifies the `X-Hub-Signature-256` signature on incoming webhook requests.
5. Restart the backend after changing webhook environment values.

A successful send response means Meta accepted the request; it does not prove delivery. The CRM remains at **Sending** until webhook events move it through **Sent → Delivered → Read**, or to **Failed** with Meta's error. If records never leave Sending, check the public callback URL, webhook subscription, app mode, phone-number subscription, and Meta webhook delivery logs.

#### The 24-hour customer-service window and client replies

Regular WhatsApp text and document messages are allowed only inside Meta's rolling 24-hour customer-service window. The window opens or renews when the client sends a message to the business number. A delivery receipt or a CRM-created outbound message does not open the window.

For a reliable test:

1. Add the recipient to Meta's allowed test-recipient list while the app is in development mode.
2. From that recipient phone, send a WhatsApp message to the configured business/test number.
3. Within 24 hours, create a WhatsApp communication in the CRM using the full international recipient number.
4. Send a plain text message first, then test a PDF/JPG document attachment.
5. Verify the CRM delivery timeline reaches Sent, Delivered, and Read as Meta webhooks arrive.

The current CRM webhook records outbound delivery states. It does **not** provide an inbound chat inbox or store the text of client replies. A client reply still opens Meta's 24-hour service window, but staff must currently read/reply to that inbound message in the connected WhatsApp business tooling. Adding a two-way CRM inbox requires inbound message persistence, media download, conversation assignment, and privacy/retention controls.

#### WhatsApp templates

Outside the 24-hour window, Meta requires an approved WhatsApp Message Template. Create and submit templates in WhatsApp Manager under the correct WABA, language, and category; define every variable and any document/image header there, then wait for Meta approval.

The **Message** templates available in CRM Admin Settings are internal text presets only. They help a user prefill a regular communication; they are not Meta-approved templates and the current Communications sender does not issue Meta `template` payloads. Therefore they cannot bypass the 24-hour window. Production support for outbound messages outside the window requires a dedicated Meta-template selector that stores the approved template name/language, validates variables and header media, and sends a Cloud API `template` message.

#### WhatsApp production checklist

- Complete Meta Business verification and put the Meta app in Live mode.
- Connect and verify the production phone number; confirm its quality and messaging limits.
- Use a long-lived System User access token and define a rotation/revocation process.
- Use a public HTTPS API origin and validate webhook signatures with the app secret.
- Keep the Graph API version configurable and test upgrades before changing versions.
- Obtain customer opt-in, provide opt-out handling, and follow Meta commerce/messaging policies.
- Restrict Admin access to credentials and never expose secrets in logs, browser responses, screenshots, or source control.
- Monitor Failed communications and Meta webhook/API logs; back up communication and audit records.
- Use durable production storage for uploaded attachments and enforce upload size/type rules.
- Run the queue worker continuously (the application startup worker processes queued and scheduled communications).

#### WhatsApp troubleshooting

- **HTTP 400:** read the exact Meta error shown on Communications. Common causes are a wrong Phone Number ID, recipient formatting, an unverified test recipient, an expired token, unsupported media, or sending free-form text outside the 24-hour window.
- **Accepted but not received:** wait for the webhook result. Check that the recipient recently messaged the business, the app/number is subscribed, and Meta did not later report Failed.
- **Always stays Sending:** the send was accepted but the webhook is missing or cannot reach the public HTTPS callback.
- **401/403:** verify the token, System User permissions, app access to the WABA/phone, and token expiry.
- **Attachment failure:** confirm the selected document still exists, its format is supported, and Meta accepts its MIME type and size.
- **Webhook verification fails:** the callback verify token must exactly match `WHATSAPP_WEBHOOK_VERIFY_TOKEN`.

Start the backend:

```bash
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Keep this terminal open. On first startup, the application creates the SQLite database and required tables automatically. If the database is empty, it also creates this local administrator account:

```text
Email: admin@example.com
Password: admin123
```

Change that password after the first login. Confirm the API is running at [http://localhost:8000/docs](http://localhost:8000/docs).

If port 8000 is already in use, find the existing process before starting another backend:

```bash
lsof -nP -iTCP:8000 -sTCP:LISTEN
```

## 4. Install and start the frontend

Open a second terminal at the repository root.

```bash
cd frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173
```

Keep this terminal open and open [http://localhost:5173](http://localhost:5173) in a browser.

## 5. Normal startup after the first installation

Backend terminal:

```bash
cd backend
source .venv/bin/activate
python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Windows PowerShell activation command:

```powershell
.\.venv\Scripts\Activate.ps1
```

Frontend terminal:

```bash
cd frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

## 6. Production build check

```bash
cd frontend
npm run build
```

The optimized frontend is written to `frontend/dist`. For production, serve it with HTTPS and route `/api`, `/auth`, `/uploads`, `/branding-files`, and `/client-files` to the backend on the same public origin. Configure `APP_ENV=production`, `PUBLIC_API_URL`, `PUBLIC_APP_URL`, `CORS_ALLOWED_ORIGINS`, a PostgreSQL `DATABASE_URL`, durable uploaded-file and backup storage, strong `SECRET_KEY` and `SETTINGS_ENCRYPTION_KEY` values, and `INITIAL_ADMIN_PASSWORD` through your deployment secret manager. Localhost values remain confined to development configuration.

## Troubleshooting

- **Safari/Chrome cannot open port 5173:** confirm the frontend terminal is still running.
- **Login says the backend is offline:** confirm [http://localhost:8000/docs](http://localhost:8000/docs) opens.
- **`Address already in use`:** another process already owns that port; inspect it before starting a duplicate server.
- **Email delivery fails:** configure valid `SMTP_*` values in `backend/.env` and restart the backend.
- **Database changes do not appear:** stop and restart the backend so startup migrations run.
- **Dependency errors:** confirm Python 3.11/3.12 and Node.js 22 are active, then reinstall from `requirements.txt` and `package-lock.json`.
