import asyncio
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app import storage
from app.models import BusinessDocument, Client, DocumentVersion, OutboundCommunication, Role, User
from app.routers import communications


class FakeResponse:
    def __enter__(self): return self
    def __exit__(self, *_): return False
    def read(self): return json.dumps({"messages": [{"id": "wamid.test"}]}).encode()


class FakeQuery:
    def __init__(self, row): self.row = row
    def filter_by(self, **_): return self
    def first(self): return self.row


class FakeDb:
    def __init__(self, row): self.row = row; self.added = []
    def query(self, *_): return FakeQuery(self.row)
    def add(self, value): self.added.append(value)
    def flush(self): pass
    def commit(self): pass


class FakeRequest:
    headers = {}
    def __init__(self, payload): self.payload = payload
    async def body(self): return json.dumps(self.payload).encode()


class CommunicationsTests(unittest.TestCase):
    def test_meta_acceptance_does_not_claim_message_was_sent(self):
        row = SimpleNamespace(
            id=1, channel="WhatsApp", status="Queued", error=None,
            failed_at=None, retry_count=0, provider_message_id=None,
        )
        db = FakeDb(row)
        with patch.object(communications, "send_whatsapp", return_value="wamid.test"):
            communications.dispatch(db, row)
        self.assertEqual(row.status, "Sending")
        self.assertEqual(row.provider_message_id, "wamid.test")
        self.assertIsNone(getattr(row, "sent_at", None))

    def test_timezone_aware_scheduled_time_is_normalized_to_utc(self):
        scheduled = datetime.now(timezone(timedelta(hours=5, minutes=30))) + timedelta(hours=1)
        payload = communications.MessagePayload(
            channel="WhatsApp",
            message_type="Document Link",
            client_id=1,
            recipient_address="+91 9306304029",
            body="Document link",
            scheduled_at=scheduled,
            send_now=False,
        )
        self.assertIsNone(payload.scheduled_at.tzinfo)
        self.assertGreater(payload.scheduled_at, datetime.utcnow())

    def test_recipient_is_normalized_and_text_payload_is_sent(self):
        row = SimpleNamespace(recipient_address="93063 04029", body="Hello", document_id=None)
        with patch.dict(os.environ, {"WHATSAPP_PHONE_NUMBER_ID": "123", "WHATSAPP_ACCESS_TOKEN": "token", "WHATSAPP_DEFAULT_COUNTRY_CODE": "91"}), patch.object(communications.urllib.request, "urlopen", return_value=FakeResponse()) as call:
            self.assertEqual(communications.send_whatsapp(FakeDb(None),row), "wamid.test")
            payload = json.loads(call.call_args.args[0].data)
            self.assertEqual(payload["to"], "919306304029")
            self.assertEqual(payload["type"], "text")

    def test_approved_template_uses_exact_saved_recipient_outside_service_window(self):
        row = SimpleNamespace(recipient_address="+91 93063 04029", body="Hello", document_id=None)
        config = {
            "phone_id":"123", "access_token":"token", "api_url":None,
            "graph_version":"v25.0", "default_country_code":"91",
            "template_name":"hello_world", "template_language":"en_US",
            "template_include_body":False,
        }
        with patch.object(communications, "whatsapp_settings", return_value=config), patch.object(communications.urllib.request, "urlopen", return_value=FakeResponse()) as call:
            self.assertEqual(communications.send_whatsapp(FakeDb(None), row), "wamid.test")
            payload = json.loads(call.call_args.args[0].data)
            self.assertEqual(payload["to"], "919306304029")
            self.assertEqual(payload["type"], "template")
            self.assertEqual(payload["template"], {"name":"hello_world", "language":{"code":"en_US"}})

    def test_template_body_is_passed_only_when_approved_template_has_variable(self):
        row = SimpleNamespace(recipient_address="919306304029", body="Booking confirmed", document_id=None)
        config = {
            "phone_id":"123", "access_token":"token", "api_url":None,
            "graph_version":"v25.0", "default_country_code":"",
            "template_name":"booking_confirmation", "template_language":"en_US",
            "template_include_body":True,
        }
        with patch.object(communications, "whatsapp_settings", return_value=config), patch.object(communications.urllib.request, "urlopen", return_value=FakeResponse()) as call:
            communications.send_whatsapp(FakeDb(None), row)
        payload = json.loads(call.call_args.args[0].data)
        self.assertEqual(payload["template"]["components"][0]["parameters"][0]["text"], "Booking confirmed")

    def test_regular_message_sends_document_by_meta_media_id(self):
        row=SimpleNamespace(recipient_address="919306304029",body="Please find the attached document",document_id=12)
        media_version=SimpleNamespace(original_name="quotation.pdf",content_type="application/pdf")
        with patch.dict(os.environ,{"WHATSAPP_PHONE_NUMBER_ID":"123","WHATSAPP_ACCESS_TOKEN":"token"}),patch.object(communications,"upload_whatsapp_media",return_value=("media.test",media_version)),patch.object(communications.urllib.request,"urlopen",return_value=FakeResponse()) as call:
            communications.send_whatsapp(FakeDb(None),row)
            payload=json.loads(call.call_args.args[0].data)
            self.assertEqual(payload["type"],"document")
            self.assertEqual(payload["document"]["id"],"media.test")
            self.assertEqual(payload["document"]["filename"],"quotation.pdf")
            self.assertEqual(payload["document"]["caption"],"Please find the attached document")

    def test_webhook_advances_sent_delivered_read(self):
        row = SimpleNamespace(id=1, provider_message_id="wamid.test", status="Sent", sent_at=object(), delivered_at=None, read_at=None, failed_at=None, error=None)
        db = FakeDb(row)
        for state in ("delivered", "read"):
            payload = {"entry": [{"changes": [{"value": {"statuses": [{"id": "wamid.test", "status": state}]}}]}]}
            asyncio.run(communications.whatsapp_webhook(FakeRequest(payload), db))
        self.assertEqual(row.status, "Read")
        self.assertIsNotNone(row.delivered_at)
        self.assertIsNotNone(row.read_at)

    def test_failed_webhook_keeps_actual_meta_error(self):
        row = SimpleNamespace(id=1, provider_message_id="wamid.test", status="Sent", sent_at=object(), delivered_at=None, read_at=None, failed_at=None, error=None)
        db = FakeDb(row)
        errors = [{"code": 131047, "title": "Re-engagement message"}]
        payload = {"entry": [{"changes": [{"value": {"statuses": [{"id": "wamid.test", "status": "failed", "errors": errors}]}}]}]}
        asyncio.run(communications.whatsapp_webhook(FakeRequest(payload), db))
        self.assertEqual(row.status, "Failed")
        self.assertIn("131047", row.error)


class ClientBoundRecipientTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        role = Role(name="Sales Executive")
        self.db.add(role); self.db.flush()
        self.user = User(name="Sales One", email="sales@example.test", password_hash="test", role_id=role.id)
        self.db.add(self.user); self.db.flush()
        self.clients = [
            Client(company_name="Alpha Client", email="alpha@example.com", phone="+91 90000 00001", assigned_to=self.user.id),
            Client(company_name="Beta Client", email="beta@example.org", phone="+44 7700 900002", assigned_to=self.user.id),
        ]
        self.db.add_all(self.clients); self.db.commit()

    def tearDown(self):
        self.db.close(); self.engine.dispose()

    def _create(self, client, channel):
        payload = communications.MessagePayload(
            channel=channel,
            message_type="Quotation" if channel == "Email" else "Customer Support",
            client_id=client.id,
            recipient_name="Overridden Name",
            recipient_address="wrong-recipient@example.test" if channel == "Email" else "+1 202 555 0199",
            subject="Client contact test" if channel == "Email" else None,
            body="Contact routing test",
        )
        communications.create(payload, self.user, self.db)
        return self.db.query(OutboundCommunication).order_by(OutboundCommunication.id.desc()).first()

    def test_two_clients_use_their_saved_email_in_smtp_messages(self):
        sent = []

        class FakeSmtp:
            def __init__(self, *_args, **_kwargs): pass
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def starttls(self): pass
            def login(self, *_args): pass
            def send_message(self, message): sent.append(message)

        rows = [self._create(client, "Email") for client in self.clients]
        with patch.object(communications, "smtp_settings", return_value={"host":"smtp.example.test","port":587,"username":None,"password":None,"sender":"crm@example.test","use_tls":False,"use_ssl":False}), patch.object(communications.smtplib, "SMTP", FakeSmtp):
            for row in rows: communications.send_email(self.db, row)
        self.assertEqual([row.recipient_address for row in rows], ["alpha@example.com", "beta@example.org"])
        self.assertEqual([message["To"] for message in sent], ["alpha@example.com", "beta@example.org"])

    def test_uploaded_file_is_a_real_email_attachment_not_a_local_link(self):
        row = self._create(self.clients[0], "Email")
        document = BusinessDocument(name="Client brief", document_type="Agreement", uploaded_by=self.user.id)
        self.db.add(document); self.db.flush()
        document.document_code = f"DOC-{document.id:06d}"
        document.current_version = 1
        with tempfile.TemporaryDirectory() as directory:
            filename = "client-brief.pdf"
            content = b"%PDF-1.4\nclient brief\n%%EOF"
            path = os.path.join(directory, "stored.pdf")
            with open(path, "wb") as handle: handle.write(content)
            self.db.add(DocumentVersion(document_id=document.id, version_number=1, original_name=filename,
                stored_name="stored.pdf", content_type="application/pdf", extension=".pdf",
                size_bytes=len(content), uploaded_by=self.user.id))
            row.document_id = document.id; self.db.commit()
            sent = []
            class FakeSmtp:
                def __init__(self, *_args, **_kwargs): pass
                def __enter__(self): return self
                def __exit__(self, *_args): return False
                def starttls(self): pass
                def login(self, *_args): pass
                def send_message(self, message): sent.append(message)
            with patch.object(communications, "resolve_document_version", side_effect=lambda db, version: version), \
                 patch.object(communications, "read_bytes", return_value=content), \
                 patch.object(communications, "smtp_settings", return_value={"host":"smtp.example.test","port":587,"username":None,"password":None,"sender":"crm@example.test","use_tls":False,"use_ssl":False}), \
                 patch.object(communications.smtplib, "SMTP", FakeSmtp):
                communications.send_email(self.db, row)
            attachments = list(sent[0].iter_attachments())
            self.assertEqual(len(attachments), 1)
            self.assertEqual(attachments[0].get_filename(), filename)
            self.assertEqual(attachments[0].get_payload(decode=True), content)
            self.assertNotIn("localhost", sent[0].get_body().get_content())

    def test_two_clients_use_their_saved_numbers_in_meta_payloads(self):
        rows = [self._create(client, "WhatsApp") for client in self.clients]
        calls = []

        def urlopen(request, timeout=0):
            calls.append(json.loads(request.data))
            return FakeResponse()

        config = {"phone_id":"123", "access_token":"provider-token", "api_url":"https://graph.example.test/messages", "graph_version":"v25.0", "default_country_code":"91"}
        with patch.object(communications, "whatsapp_settings", return_value=config), patch.object(communications.urllib.request, "urlopen", side_effect=urlopen):
            for row in rows: communications.send_whatsapp(self.db, row)
        self.assertEqual([row.recipient_address for row in rows], ["919000000001", "447700900002"])
        self.assertEqual([payload["to"] for payload in calls], ["919000000001", "447700900002"])


if __name__ == "__main__": unittest.main()
