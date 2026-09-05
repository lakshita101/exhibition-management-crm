import base64
import json
from email.message import EmailMessage

import pytest

from app import email_transport


def test_https_transport_preserves_message_and_attachment(monkeypatch):
    captured = {}

    class Response:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def read(self): return b'{"id":"email-123"}'

    def urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["authorization"] = request.headers["Authorization"]
        captured["payload"] = json.loads(request.data)
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr(email_transport.urllib.request, "urlopen", urlopen)
    message = EmailMessage()
    message["From"] = "CRM <crm@example.com>"
    message["To"] = "client@example.com"
    message["Subject"] = "Quotation QT-1"
    message.set_content("Please find your quotation attached.")
    message.add_alternative("<p>Please find your quotation attached.</p>", subtype="html")
    message.add_attachment(b"%PDF-test", maintype="application", subtype="pdf", filename="QT-1.pdf")

    client = email_transport.HTTPSMailer("https://api.resend.com/emails", 443, timeout=20)
    client.login("api", "test-api-key")
    result = client.send_message(message)

    assert result == {"id": "email-123"}
    assert captured["url"] == "https://api.resend.com/emails"
    assert captured["authorization"] == "Bearer test-api-key"
    assert captured["payload"]["from"] == "CRM <crm@example.com>"
    assert captured["payload"]["to"] == ["client@example.com"]
    assert captured["payload"]["subject"] == "Quotation QT-1"
    assert "quotation attached" in captured["payload"]["text"]
    assert captured["payload"]["html"].startswith("<p>")
    assert captured["payload"]["attachments"] == [{
        "filename": "QT-1.pdf",
        "content": base64.b64encode(b"%PDF-test").decode("ascii"),
    }]


def test_transport_rejects_non_https_or_non_443_endpoint(monkeypatch):
    monkeypatch.setenv("EMAIL_API_KEY", "test-key")
    message = EmailMessage()
    message["From"] = "crm@example.com"
    message["To"] = "client@example.com"
    message["Subject"] = "Test"
    message.set_content("Test")

    with pytest.raises(RuntimeError, match="HTTPS on port 443"):
        email_transport.HTTPSMailer("http://api.example.com/emails").send_message(message)
    with pytest.raises(RuntimeError, match="HTTPS on port 443"):
        email_transport.HTTPSMailer("https://api.example.com:8443/emails").send_message(message)
