import os
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")
APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
DATA_DIR = Path(os.getenv("APP_DATA_DIR", str(BASE_DIR))).expanduser().resolve()
DEVELOPMENT_SECRET = "development-only-secret-change-before-production-2026"

if APP_ENV not in {"development", "staging", "production", "test"}:
    raise RuntimeError("APP_ENV must be development, staging, production, or test")


def data_path(name: str) -> Path:
    return DATA_DIR / name


def business_today():
    zone_name = os.getenv("APP_TIME_ZONE", "Asia/Kolkata")
    try:
        return datetime.now(ZoneInfo(zone_name)).date()
    except ZoneInfoNotFoundError as exc:
        raise RuntimeError(f"APP_TIME_ZONE is invalid: {zone_name}") from exc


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


def use_startup_schema_compatibility() -> bool:
    """Keep legacy local demos working; deployments use Alembic explicitly."""
    default = "true" if APP_ENV in {"development", "test"} else "false"
    return os.getenv("RUN_STARTUP_SCHEMA_COMPATIBILITY", default).lower() in {"1", "true", "yes"}


def validate_deployment_configuration() -> None:
    if APP_ENV not in {"staging", "production"}:
        return
    required = ["DATABASE_URL", "SECRET_KEY", "SETTINGS_ENCRYPTION_KEY", "PUBLIC_API_URL", "CORS_ALLOWED_ORIGINS"]
    missing = [name for name in required if not os.getenv(name, "").strip()]
    if missing:
        raise RuntimeError(f"Missing required {APP_ENV} configuration: {', '.join(missing)}")
    database_url = os.getenv("DATABASE_URL", "")
    if not database_url.startswith(("postgresql://", "postgresql+psycopg2://")):
        raise RuntimeError(f"DATABASE_URL must use PostgreSQL in {APP_ENV}")
    if "localhost" in public_api_url() or not public_api_url().startswith("https://"):
        raise RuntimeError(f"PUBLIC_API_URL must be a public HTTPS URL in {APP_ENV}")
