import os
import ipaddress
from urllib.parse import urlparse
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
    """Return the browser-facing backend origin."""
    default = "http://localhost:8000" if APP_ENV in {"development", "test"} else ""
    return os.getenv("PUBLIC_API_URL", default).strip().rstrip("/")


def public_app_url() -> str:
    """Return the configured origin used in client-facing action links.

    Local development deliberately defaults to the backend because the secure
    design-review and quotation-response pages are served by FastAPI. Deployed
    environments must explicitly provide their public HTTPS application URL.
    """
    default = "http://localhost:8000" if APP_ENV in {"development", "test"} else ""
    return os.getenv("PUBLIC_APP_URL", default).strip().rstrip("/")


def is_public_https_origin(value: str) -> bool:
    if not value:
        return False
    try:
        parsed = urlparse(value)
        hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    except ValueError:
        return False
    if (
        parsed.scheme != "https"
        or not hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
        or hostname == "localhost"
        or hostname.endswith(".localhost")
        or hostname.endswith(".local")
        or hostname.endswith(".internal")
        or hostname.endswith(".test")
        or hostname.endswith(".example")
        or hostname.endswith(".invalid")
        or hostname.endswith(".trycloudflare.com")
        or hostname.endswith(".ngrok-free.app")
        or hostname.endswith(".ngrok.io")
        or hostname.endswith(".loca.lt")
    ):
        return False
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        return True
    return not (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_unspecified
        or address.is_reserved
    )


def is_local_development_origin(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except ValueError:
        return False
    return (
        parsed.scheme == "http"
        and (parsed.hostname or "").lower() in {"localhost", "127.0.0.1", "::1"}
        and not parsed.username
        and not parsed.password
        and not parsed.query
        and not parsed.fragment
        and parsed.path in {"", "/"}
    )


def external_action_url(path: str) -> str:
    """Build a client action link from the single configured application URL."""
    base = public_app_url()
    valid_local = APP_ENV in {"development", "test"} and is_local_development_origin(base)
    if not (is_public_https_origin(base) or valid_local):
        raise RuntimeError(
            "Configure PUBLIC_APP_URL with the application origin used by client action emails"
        )
    return f"{base}/{path.lstrip('/')}"


def cors_allowed_origins() -> list[str]:
    raw = os.getenv("CORS_ALLOWED_ORIGINS", "")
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
    required = ["DATABASE_URL", "SECRET_KEY", "SETTINGS_ENCRYPTION_KEY", "PUBLIC_API_URL", "PUBLIC_APP_URL", "CORS_ALLOWED_ORIGINS"]
    missing = [name for name in required if not os.getenv(name, "").strip()]
    if missing:
        raise RuntimeError(f"Missing required {APP_ENV} configuration: {', '.join(missing)}")
    database_url = os.getenv("DATABASE_URL", "")
    if not database_url.startswith(("postgresql://", "postgresql+psycopg2://")):
        raise RuntimeError(f"DATABASE_URL must use PostgreSQL in {APP_ENV}")
    if not is_public_https_origin(public_api_url()):
        raise RuntimeError(f"PUBLIC_API_URL must be a public HTTPS URL in {APP_ENV}")
    if not is_public_https_origin(public_app_url()):
        raise RuntimeError(f"PUBLIC_APP_URL must be a public HTTPS URL in {APP_ENV}")
