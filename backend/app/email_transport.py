"""SMTP-compatible facade that delivers EmailMessage objects over HTTPS."""
import base64
import json
import os
import urllib.error
import urllib.request
from email.message import EmailMessage
from email.utils import getaddresses
from urllib.parse import urlparse


class HTTPSMailer:
    def __init__(self, endpoint=None, _port=443, timeout=20, **_kwargs):
        self.endpoint = endpoint or os.getenv("EMAIL_API_URL", "https://api.resend.com/emails")
        self.timeout = timeout
        self.api_key = os.getenv("EMAIL_API_KEY", "").strip()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def starttls(self):
        return None

    def login(self, _username, password):
        self.api_key = password or self.api_key

    def send_message(self, message: EmailMessage):
        parsed = urlparse(self.endpoint)
        if parsed.scheme != "https" or parsed.port not in {None, 443}:
            raise RuntimeError("EMAIL_API_URL must use HTTPS on port 443")
        if not self.api_key:
            raise RuntimeError("EMAIL_API_KEY is not configured")

        recipients = [address for _, address in getaddresses(message.get_all("To", [])) if address]
        payload = {
            "from": message.get("From", ""),
            "to": recipients,
            "subject": message.get("Subject", ""),
        }
        attachments = []
        for part in message.walk():
            disposition = part.get_content_disposition()
            if disposition == "attachment":
                attachments.append({
                    "filename": part.get_filename() or "attachment",
                    "content": base64.b64encode(part.get_payload(decode=True) or b"").decode("ascii"),
                })
            elif part.get_content_type() == "text/plain" and "text" not in payload:
                payload["text"] = part.get_content()
            elif part.get_content_type() == "text/html" and "html" not in payload:
                payload["html"] = part.get_content()
        if attachments:
            payload["attachments"] = attachments

        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"Email API rejected the message (HTTP {exc.code})") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError("Email API could not be reached over HTTPS") from exc


SMTP = HTTPSMailer
SMTP_SSL = HTTPSMailer
