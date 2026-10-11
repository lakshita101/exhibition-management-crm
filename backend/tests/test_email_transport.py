import base64
import json
import urllib.error
from io import BytesIO
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser

import pytest

from app import email_transport


def message_with_attachment():
    message = EmailMessage()
    message["From"] = "CRM <crm@example.com>"
    message["To"] = "client@example.com"
    message["Subject"] = "Quotation QT-1"
    message.set_content("Please find your quotation attached.")
    message.add_alternative("<p>Please find your quotation attached.</p>", subtype="html")
    message.add_attachment(b"%PDF-test", maintype="application", subtype="pdf", filename="QT-1.pdf")
    return message


def decoded_message(raw):
    return BytesParser(policy=policy.default).parsebytes(raw)


def assert_preserved(message):
    assert message["From"] == "CRM <crm@example.com>"
    assert message["To"] == "client@example.com"
    assert message["Subject"] == "Quotation QT-1"
    assert "quotation attached" in message.get_body(preferencelist=("plain",)).get_content()
    attachment = next(message.iter_attachments())
    assert attachment.get_filename() == "QT-1.pdf"
    assert attachment.get_payload(decode=True) == b"%PDF-test"


def test_gmail_api_uses_https_and_preserves_complete_mime_message(monkeypatch):
    captured = {}

    class Response:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def read(self): return b'{"id":"gmail-message-123"}'

    def urlopen(request, timeout):
        captured.update(url=request.full_url, headers=request.headers, data=request.data, timeout=timeout)
        return Response()

    monkeypatch.setenv("EMAIL_API_PROVIDER", "gmail")
    monkeypatch.setattr(email_transport.urllib.request, "urlopen", urlopen)
    client = email_transport.HTTPSMailer(timeout=20)
    client.login("oauth2", "gmail-access-token")
    assert client.send_message(message_with_attachment()) == {"id": "gmail-message-123"}

    assert captured["url"] == email_transport.PROVIDER_ENDPOINTS["gmail"]
    assert captured["headers"]["Authorization"] == "Bearer gmail-access-token"
    encoded = json.loads(captured["data"])["raw"]
    raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    assert_preserved(decoded_message(raw))


def test_microsoft_graph_uses_https_and_preserves_complete_mime_message(monkeypatch):
    captured = {}

    class Response:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def read(self): return b""

    def urlopen(request, timeout):
        captured.update(url=request.full_url, headers=request.headers, data=request.data, timeout=timeout)
        return Response()

    monkeypatch.setenv("EMAIL_API_PROVIDER", "microsoft")
    monkeypatch.setattr(email_transport.urllib.request, "urlopen", urlopen)
    client = email_transport.HTTPSMailer(timeout=20)
    client.login("oauth2", "graph-access-token")
    assert client.send_message(message_with_attachment()) == {}

    assert captured["url"] == email_transport.PROVIDER_ENDPOINTS["microsoft"]
    assert captured["headers"]["Authorization"] == "Bearer graph-access-token"
    assert captured["headers"]["Content-type"] == "text/plain"
    assert_preserved(decoded_message(base64.b64decode(captured["data"])))


def test_transport_rejects_non_official_or_non_https_endpoint(monkeypatch):
    monkeypatch.setenv("EMAIL_API_PROVIDER", "gmail")
    monkeypatch.setenv("EMAIL_API_ACCESS_TOKEN", "test-token")
    with pytest.raises(RuntimeError, match="HTTPS on port 443"):
        email_transport.HTTPSMailer("http://gmail.googleapis.com/send").send_message(message_with_attachment())
    with pytest.raises(RuntimeError, match="official Gmail or Microsoft Graph"):
        email_transport.HTTPSMailer("https://example.com/send").send_message(message_with_attachment())


def test_gmail_refreshes_oauth_token_before_sending(monkeypatch):
    requests = []

    class Response:
        def __init__(self, body): self.body = body
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def read(self): return self.body

    def urlopen(request, timeout):
        requests.append(request)
        if request.full_url == "https://oauth2.googleapis.com/token":
            return Response(b'{"access_token":"fresh-token"}')
        return Response(b'{"id":"sent"}')

    monkeypatch.setenv("EMAIL_API_PROVIDER", "gmail")
    monkeypatch.setenv("EMAIL_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("EMAIL_OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("EMAIL_OAUTH_REFRESH_TOKEN", "refresh-token")
    monkeypatch.delenv("EMAIL_API_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr(email_transport.urllib.request, "urlopen", urlopen)

    assert email_transport.HTTPSMailer().send_message(message_with_attachment()) == {"id": "sent"}
    assert requests[0].full_url == "https://oauth2.googleapis.com/token"
    assert requests[1].headers["Authorization"] == "Bearer fresh-token"


def test_invalid_refresh_token_uses_configured_access_token_without_hiding_failure(monkeypatch):
    requests = []

    class Response:
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def read(self): return b'{"id":"sent-with-fallback"}'

    def urlopen(request, timeout):
        requests.append(request)
        if request.full_url == "https://oauth2.googleapis.com/token":
            raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", {},
                BytesIO(b'{"error":"invalid_grant","error_description":"Token has been expired or revoked."}'))
        return Response()

    monkeypatch.setenv("EMAIL_API_PROVIDER", "gmail")
    monkeypatch.setenv("EMAIL_API_ACCESS_TOKEN", "still-valid-access-token")
    monkeypatch.setenv("EMAIL_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("EMAIL_OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("EMAIL_OAUTH_REFRESH_TOKEN", "revoked-refresh-token")
    monkeypatch.setattr(email_transport.urllib.request, "urlopen", urlopen)

    assert email_transport.HTTPSMailer().send_message(message_with_attachment()) == {"id": "sent-with-fallback"}
    assert requests[1].headers["Authorization"] == "Bearer still-valid-access-token"


def test_invalid_refresh_token_reports_safe_actionable_google_error(monkeypatch):
    def urlopen(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", {},
            BytesIO(b'{"error":"invalid_grant","error_description":"Token has been expired or revoked."}'))

    monkeypatch.setenv("EMAIL_API_PROVIDER", "gmail")
    monkeypatch.delenv("EMAIL_API_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("EMAIL_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("EMAIL_OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("EMAIL_OAUTH_REFRESH_TOKEN", "secret-refresh-token")
    monkeypatch.setattr(email_transport.urllib.request, "urlopen", urlopen)

    with pytest.raises(RuntimeError, match=r"Google \(invalid_grant\).+expired or been revoked") as error:
        email_transport.HTTPSMailer().send_message(message_with_attachment())
    assert "secret-refresh-token" not in str(error.value)


def test_invalid_rapt_reports_google_session_policy_without_leaking_response(monkeypatch):
    def urlopen(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", {}, BytesIO(
            b'{"error":"invalid_grant","error_subtype":"invalid_rapt",'
            b'"error_description":"reauth related error (invalid_rapt)","secret":"do-not-report"}'
        ))

    monkeypatch.setenv("EMAIL_API_PROVIDER", "gmail")
    monkeypatch.delenv("EMAIL_API_ACCESS_TOKEN", raising=False)
    monkeypatch.setenv("EMAIL_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("EMAIL_OAUTH_CLIENT_SECRET", "client-secret")
    monkeypatch.setenv("EMAIL_OAUTH_REFRESH_TOKEN", "secret-refresh-token")
    monkeypatch.setattr(email_transport.urllib.request, "urlopen", urlopen)

    with pytest.raises(RuntimeError, match="session policy") as error:
        email_transport.HTTPSMailer().send_message(message_with_attachment())
    assert "do-not-report" not in str(error.value)
    assert "secret-refresh-token" not in str(error.value)
