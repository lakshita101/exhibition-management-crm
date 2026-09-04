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


def file_storage_backend() -> str:
    value = os.getenv("FILE_STORAGE_BACKEND", "b2").strip().lower()
    if value != "b2":
        raise RuntimeError("FILE_STORAGE_BACKEND must be b2; local file storage is not supported")
    return "b2"


def validate_file_storage_configuration() -> None:
    """Require the shared B2 adapter in every runtime environment."""
    file_storage_backend()
    required = ("B2_BUCKET_NAME", "B2_ENDPOINT_URL", "B2_KEY_ID", "B2_APPLICATION_KEY")
    missing = [name for name in required if not os.getenv(name, "").strip()]
    if missing:
        raise RuntimeError("Missing required B2 file-storage configuration: " + ", ".join(missing))
    endpoint = os.getenv("B2_ENDPOINT_URL", "").strip()
    if not endpoint.startswith("https://") or not endpoint.rstrip("/").endswith(".backblazeb2.com"):
        raise RuntimeError("B2_ENDPOINT_URL must be the bucket region's Backblaze HTTPS S3 endpoint")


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


def run_in_process_background_worker() -> bool:
    """Allow the convenient scheduler thread only for local development.

    Staging and production use the dedicated worker process so web-process
    scaling cannot execute the same scheduled work more than once.
    """
    default = "true" if APP_ENV in {"development", "test"} else "false"
    return os.getenv("RUN_IN_PROCESS_BACKGROUND_WORKER", default).lower() in {"1", "true", "yes"}


def serve_frontend() -> bool:
    default = "true" if APP_ENV in {"staging", "production"} else "false"
    return os.getenv("SERVE_FRONTEND", default).lower() in {"1", "true", "yes"}


def require_smtp() -> bool:
    """Require an outbound mail transport in deployed environments by default."""
    default = "true" if APP_ENV in {"staging", "production"} else "false"
    return os.getenv("SMTP_REQUIRED", default).lower() in {"1", "true", "yes"}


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
    origins = cors_allowed_origins()
    if not origins or "*" in origins:
        raise RuntimeError(f"CORS_ALLOWED_ORIGINS must contain explicit HTTPS origins in {APP_ENV}")
    invalid_origins = [origin for origin in origins if not is_public_https_origin(origin)]
    if invalid_origins:
        raise RuntimeError(
            f"CORS_ALLOWED_ORIGINS contains non-public or non-HTTPS origins in {APP_ENV}: "
            + ", ".join(invalid_origins)
        )
    if run_in_process_background_worker():
        raise RuntimeError(
            f"RUN_IN_PROCESS_BACKGROUND_WORKER must be false in {APP_ENV}; use the dedicated worker process"
        )
    validate_file_storage_configuration()
    if os.getenv("POSTGRES_BACKUP_PROVIDER", "").strip().lower() not in {"heroku", "managed", "external"}:
        raise RuntimeError(
            f"POSTGRES_BACKUP_PROVIDER must identify the managed PostgreSQL backup provider in {APP_ENV}"
        )
    if require_smtp():
        smtp_missing = [
            name for name in ("SMTP_HOST", "SMTP_FROM_EMAIL") if not os.getenv(name, "").strip()
        ]
        if smtp_missing:
            raise RuntimeError(
                f"Missing required outbound-email configuration: {', '.join(smtp_missing)}"
            )
        try:
            smtp_port = int(os.getenv("SMTP_PORT", "587"))
        except ValueError as exc:
            raise RuntimeError("SMTP_PORT must be a valid port number") from exc
        if not 1 <= smtp_port <= 65535:
            raise RuntimeError("SMTP_PORT must be between 1 and 65535")
        smtp_tls = os.getenv("SMTP_USE_TLS", "true").lower() in {"1", "true", "yes"}
        smtp_ssl = os.getenv("SMTP_USE_SSL", "false").lower() in {"1", "true", "yes"}
        if smtp_tls and smtp_ssl:
            raise RuntimeError("SMTP_USE_TLS and SMTP_USE_SSL cannot both be enabled")
        smtp_username = os.getenv("SMTP_USERNAME", "").strip()
        smtp_password = os.getenv("SMTP_PASSWORD", "").strip()
        if bool(smtp_username) != bool(smtp_password):
            raise RuntimeError("SMTP_USERNAME and SMTP_PASSWORD must be configured together")
