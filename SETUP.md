# Globesctive CRM setup

These steps run the complete CRM locally on a new macOS, Linux, or Windows device. The frontend and backend must both run on the same device because the development configuration uses `localhost`.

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
DATABASE_URL=sqlite:///./auth_app.db
ACCESS_TOKEN_EXPIRE_MINUTES=60
ENFORCE_HTTPS=false
```

SMTP and WhatsApp values are optional for local testing. Email and WhatsApp delivery will not work until valid provider credentials are supplied.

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

The optimized frontend is written to `frontend/dist`. Production deployment additionally requires HTTPS, a production PostgreSQL database, Nginx or another reverse proxy, production file storage, secure SMTP credentials, backups, and replacement of the development `localhost` URLs.

## Troubleshooting

- **Safari/Chrome cannot open port 5173:** confirm the frontend terminal is still running.
- **Login says the backend is offline:** confirm [http://localhost:8000/docs](http://localhost:8000/docs) opens.
- **`Address already in use`:** another process already owns that port; inspect it before starting a duplicate server.
- **Email delivery fails:** configure valid `SMTP_*` values in `backend/.env` and restart the backend.
- **Database changes do not appear:** stop and restart the backend so startup migrations run.
- **Dependency errors:** confirm Python 3.11/3.12 and Node.js 22 are active, then reinstall from `requirements.txt` and `package-lock.json`.
