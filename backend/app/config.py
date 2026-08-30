import os
from pathlib import Path
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")
APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
DATA_DIR = Path(os.getenv("APP_DATA_DIR", str(BASE_DIR))).expanduser().resolve()
DEVELOPMENT_SECRET = "development-only-secret-change-before-production-2026"


def data_path(name: str) -> Path:
    return DATA_DIR / name


def public_api_url() -> str:
    return os.getenv("PUBLIC_API_URL", "http://localhost:8000").rstrip("/")


def cors_allowed_origins() -> list[str]:
    raw = os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:5173")
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def application_secret() -> str:
    value = os.getenv("SECRET_KEY", DEVELOPMENT_SECRET)
    if APP_ENV == "production" and value == DEVELOPMENT_SECRET:
        raise RuntimeError("SECRET_KEY must be configured for production")
    return value


def settings_encryption_secret() -> str:
    value = os.getenv("SETTINGS_ENCRYPTION_KEY") or application_secret()
    if APP_ENV == "production" and value == application_secret():
        raise RuntimeError("SETTINGS_ENCRYPTION_KEY must be separate in production")
    return value


def initial_admin_password() -> str:
    value = os.getenv("INITIAL_ADMIN_PASSWORD", "admin123")
    if APP_ENV == "production" and value == "admin123":
        raise RuntimeError("INITIAL_ADMIN_PASSWORD must be configured for production")
    return value
