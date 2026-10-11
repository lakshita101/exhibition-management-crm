"""SMTP-compatible facade for Gmail API or Microsoft Graph over HTTPS."""
import base64
import json
import os
import urllib.error
import urllib.request
from email.message import EmailMessage
from urllib.parse import urlencode, urlparse


PROVIDER_ENDPOINTS = {
    "gmail": "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
    "microsoft": "https://graph.microsoft.com/v1.0/me/sendMail",
}


def provider_name() -> str:
    value = os.getenv("EMAIL_API_PROVIDER", "gmail").strip().lower()
    value = {"google": "gmail", "outlook": "microsoft", "graph": "microsoft"}.get(value, value)
    if value not in PROVIDER_ENDPOINTS:
        raise RuntimeError("EMAIL_API_PROVIDER must be gmail or microsoft")
    return value


def provider_endpoint(provider: str | None = None) -> str:
    return PROVIDER_ENDPOINTS[provider or provider_name()]


def _oauth_refresh_configured() -> bool:
    return all(os.getenv(name, "").strip() for name in (
        "EMAIL_OAUTH_CLIENT_ID", "EMAIL_OAUTH_CLIENT_SECRET", "EMAIL_OAUTH_REFRESH_TOKEN"
    ))


def _oauth_refresh_error(provider: str, exc: Exception) -> RuntimeError:
    service = "Google" if provider == "gmail" else "Microsoft"
    code = "oauth_error"
    description = ""
    subtype = ""
    if isinstance(exc, urllib.error.HTTPError):
        try:
            payload = json.loads(exc.read().decode("utf-8", errors="replace"))
            code = str(payload.get("error") or code)
            description = str(payload.get("error_description") or "")
            subtype = str(payload.get("error_subtype") or "")
        except (ValueError, AttributeError, OSError):
            pass
    safe_code = "".join(character for character in code if character.isalnum() or character in {"_", "-"}) or "oauth_error"
    safe_subtype = "".join(character for character in subtype if character.isalnum() or character in {"_", "-"})
    if safe_code == "invalid_grant":
        # Google intentionally groups several credential lifecycle failures under
        # invalid_grant. Preserve only its known, non-secret diagnostic values.
        if safe_subtype == "invalid_rapt":
            guidance = "Google requires the account to reauthenticate because of its session policy"
        elif description.strip().lower() == "token has been expired or revoked.":
            guidance = "Google reports that the refresh token has expired or been revoked"
        else:
            guidance = "the refresh token is expired, revoked, malformed, or was issued to a different OAuth client"
    elif safe_code in {"invalid_client", "unauthorized_client"}:
        guidance = "the OAuth client ID/secret is invalid or does not match the client that issued the refresh token"
    else:
        guidance = "the OAuth provider rejected the configured credentials"
    return RuntimeError(f"Email OAuth refresh rejected by {service} ({safe_code}): {guidance}")


def _refreshed_access_token(provider: str, timeout: int) -> str:
    client_id = os.getenv("EMAIL_OAUTH_CLIENT_ID", "").strip()
    client_secret = os.getenv("EMAIL_OAUTH_CLIENT_SECRET", "").strip()
    refresh_token = os.getenv("EMAIL_OAUTH_REFRESH_TOKEN", "").strip()
    if not all((client_id, client_secret, refresh_token)):
        return ""
    if provider == "gmail":
        endpoint = "https://oauth2.googleapis.com/token"
        fields = {"client_id": client_id, "client_secret": client_secret,
                  "refresh_token": refresh_token, "grant_type": "refresh_token"}
    else:
        tenant = os.getenv("EMAIL_MICROSOFT_TENANT_ID", "common").strip() or "common"
        endpoint = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
        fields = {"client_id": client_id, "client_secret": client_secret,
                  "refresh_token": refresh_token, "grant_type": "refresh_token",
                  "scope": "https://graph.microsoft.com/Mail.Send offline_access"}
    request = urllib.request.Request(
        endpoint, data=urlencode(fields).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            token = json.loads(response.read()).get("access_token", "")
    except urllib.error.HTTPError as exc:
        raise _oauth_refresh_error(provider, exc) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError("Email OAuth token endpoint could not be reached over HTTPS") from exc
    except ValueError as exc:
        raise RuntimeError("Email OAuth token endpoint returned an invalid response") from exc
    if not token:
        raise RuntimeError("Email account OAuth token refresh returned no access token")
    return token


class HTTPSMailer:
    def __init__(self, endpoint=None, _port=443, timeout=20, **_kwargs):
        self.provider = provider_name()
        self.endpoint = endpoint or provider_endpoint(self.provider)
        self.timeout = timeout
        self.access_token = os.getenv("EMAIL_API_ACCESS_TOKEN", "").strip()

    def __enter__(self): return self
    def __exit__(self, *_args): return False
    def starttls(self): return None

    def login(self, _username, password):
        self.access_token = password or self.access_token

    def send_message(self, message: EmailMessage):
        parsed = urlparse(self.endpoint)
        if parsed.scheme != "https" or parsed.port not in {None, 443}:
            raise RuntimeError("Email API must use HTTPS on port 443")
        if self.endpoint != provider_endpoint(self.provider):
            raise RuntimeError("Email API endpoint must be the official Gmail or Microsoft Graph endpoint")
        refresh_error = None
        if _oauth_refresh_configured():
            try:
                self.access_token = _refreshed_access_token(self.provider, self.timeout)
            except RuntimeError as exc:
                refresh_error = exc
                if not self.access_token:
                    raise
        if not self.access_token:
            raise RuntimeError("Configure EMAIL_API_ACCESS_TOKEN or complete EMAIL_OAUTH_* credentials")

        raw_message = message.as_bytes()
        headers = {"Authorization": f"Bearer {self.access_token}"}
        if self.provider == "gmail":
            data = json.dumps({"raw": base64.urlsafe_b64encode(raw_message).decode("ascii").rstrip("=")}).encode()
            headers["Content-Type"] = "application/json"
        else:
            data = base64.b64encode(raw_message)
            headers["Content-Type"] = "text/plain"

        request = urllib.request.Request(self.endpoint, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = response.read()
                return json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and refresh_error:
                raise RuntimeError(f"{refresh_error}; the fallback access token was also rejected or expired") from exc
            raise RuntimeError(f"Email API rejected the message (HTTP {exc.code})") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError("Email API could not be reached over HTTPS") from exc


SMTP = HTTPSMailer
SMTP_SSL = HTTPSMailer
