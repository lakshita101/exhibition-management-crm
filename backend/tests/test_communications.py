import asyncio
import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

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


if __name__ == "__main__": unittest.main()
