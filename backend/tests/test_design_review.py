import hashlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (BusinessDocument, Client, ClientQuotation, DesignRequest,
                        DesignFeedback, DesignReviewToken, DesignVersion, DocumentVersion, Invoice, Lead,
                        QuotationLineItem, Role, User)
from app.routers import designs, invoices, quotations


class FakeSmtp:
    sent = None

    def __init__(self, *_args, **_kwargs): pass
    def __enter__(self): return self
    def __exit__(self, *_args): return False
    def starttls(self): pass
    def login(self, *_args): pass
    def send_message(self, message): FakeSmtp.sent = message


class DesignReviewTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        sales_role = Role(name="Sales Executive")
        design_role = Role(name="Design Team")
        finance_role = Role(name="Finance Team")
        self.db.add_all([sales_role, design_role, finance_role]); self.db.flush()
        self.sales = User(name="Sales", email="sales@example.com", password_hash="x", role_id=sales_role.id)
        self.designer = User(name="Designer", email="design@example.com", password_hash="x", role_id=design_role.id)
        self.finance = User(name="Finance", email="finance@example.com", password_hash="x", role_id=finance_role.id)
        self.db.add_all([self.sales, self.designer, self.finance]); self.db.flush()
        self.lead = Lead(company_name="Acme", email="client@example.com", assigned_to=self.sales.id, created_by=self.sales.id, status="Design Request")
        self.client = Client(client_code="CLIENT-TEST", company_name="Acme", email="client@example.com", client_type="Design Client", workflow_stage="Client Review", converted_from_lead_id=None, assigned_to=self.sales.id)
        self.db.add_all([self.lead, self.client]); self.db.flush()
        self.request = DesignRequest(request_code="DESIGN-TEST", client_id=self.client.id, lead_id=self.lead.id, sales_executive_id=self.sales.id, assigned_designer_id=self.designer.id, status="Client Review", current_stage="Client Review")
        self.db.add(self.request); self.db.flush()
        document = BusinessDocument(name="Design", document_type="Booth Design", uploaded_by=self.designer.id, client_id=self.client.id)
        self.db.add(document); self.db.flush()
        self.version = DesignVersion(design_request_id=self.request.id, version_number=1, label="Concept", document_id=document.id, status="Client Reviewing", uploaded_by=self.designer.id)
        self.db.add(self.version); self.db.flush()
        self.raw_token = "secure-review-token"
        self.db.add(DesignReviewToken(design_request_id=self.request.id, design_version_id=self.version.id, token_hash=hashlib.sha256(self.raw_token.encode()).hexdigest(), recipient=self.client.email, expires_at=datetime.utcnow() + timedelta(days=7)))
        self.db.commit()

    def tearDown(self): self.db.close()

    def test_review_email_contains_secure_link_and_attachment(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "design.pdf"
            path.write_bytes(b"%PDF-1.4 test")
            file = SimpleNamespace(content_type="application/pdf", original_name="design.pdf")
            with patch.dict("os.environ", {"SMTP_HOST":"smtp.test", "SMTP_FROM_EMAIL":"crm@example.com"}, clear=False), patch.object(designs.smtplib, "SMTP", FakeSmtp):
                designs.send_design_review_email("client@example.com", "Acme", "DESIGN-TEST", 1, "https://crm.test/review/token", file, path)
        message = FakeSmtp.sent
        self.assertIn("Here’s your design for review", message["Subject"])
        self.assertIn("https://crm.test/review/token", message.get_body(preferencelist=("plain",)).get_content())
        self.assertEqual(message.iter_attachments().__next__().get_filename(), "design.pdf")

    def test_internal_design_alerts_do_not_send_email(self):
        with patch("app.routers.notifications.create_notification") as create:
            designs.notify(self.db, self.sales.id, self.request, "Design assigned", "Internal update", "test-key")
        self.assertFalse(create.call_args.kwargs["deliver_email"])

    def decide(self, decision, comments=""):
        file = SimpleNamespace(content_type="application/pdf", original_name="design.pdf")
        with patch.object(designs, "notify"), patch.object(designs, "design_file", return_value=(file, Path("design.pdf"))):
            designs.complete_public_review(self.db, self.raw_token, decision, comments)
        self.db.refresh(self.lead); self.db.refresh(self.client); self.db.refresh(self.request); self.db.refresh(self.version)

    def test_approve_updates_lead_and_client(self):
        self.decide("Approved", "Looks good")
        self.assertEqual(self.lead.status, "Converted")
        self.assertEqual(self.client.workflow_stage, "Design Approved")
        self.assertEqual(self.request.current_stage, "Client Approval")
        self.assertTrue(self.version.is_final)

    def test_request_changes_loops_to_revision(self):
        self.decide("Changes Requested", "Please move the logo")
        self.assertEqual(self.lead.status, "Design Request")
        self.assertEqual(self.client.workflow_stage, "Design Revision")
        self.assertEqual(self.request.current_stage, "Revision")
        self.assertEqual(self.version.status, "Changes Requested")
        feedback = self.db.query(DesignFeedback).filter_by(design_version_id=self.version.id).one()
        self.assertEqual(feedback.feedback_type, "Changes Requested")
        self.assertEqual(feedback.feedback, "Please move the logo")

    def test_reject_marks_lead_lost(self):
        self.decide("Rejected", "The direction is not suitable")
        self.assertEqual(self.lead.status, "Lost")
        self.assertEqual(self.client.workflow_stage, "Lost")
        self.assertEqual(self.request.status, "Rejected")
        feedback = self.db.query(DesignFeedback).filter_by(design_version_id=self.version.id).one()
        self.assertEqual(feedback.feedback_type, "Rejected")

    def test_version_serializes_multiple_files_without_replacing_v1(self):
        primary = self.version.document
        primary.current_version = 1
        self.db.add(DocumentVersion(document_id=primary.id, version_number=1, original_name="front.pdf",
            stored_name="front-test.pdf", content_type="application/pdf", extension=".pdf", size_bytes=10,
            uploaded_by=self.designer.id))
        extra = BusinessDocument(name="Design side", document_type="Booth Design", uploaded_by=self.designer.id,
            client_id=self.client.id, current_version=1)
        self.db.add(extra); self.db.flush()
        self.db.add(DocumentVersion(document_id=extra.id, version_number=1, original_name="side.png",
            stored_name="side-test.png", content_type="image/png", extension=".png", size_bytes=10,
            uploaded_by=self.designer.id))
        self.version.extra_document_ids = json.dumps([extra.id])
        self.db.commit()
        serialized = designs.serialize_version(self.db, self.version)
        self.assertEqual([item["filename"] for item in serialized["files"]], ["front.pdf", "side.png"])

    def test_v1_change_request_v2_review_and_approval_cycle(self):
        self.decide("Changes Requested", "Please revise the entrance")
        v1_id = self.version.id
        document = BusinessDocument(name="Revised design", document_type="Booth Design",
            uploaded_by=self.designer.id, client_id=self.client.id)
        self.db.add(document); self.db.flush()
        v2 = DesignVersion(design_request_id=self.request.id, version_number=2, label="Revised entrance",
            document_id=document.id, status="Client Reviewing", uploaded_by=self.designer.id)
        self.db.add(v2); self.db.flush()
        raw_v2 = "secure-review-token-v2"
        self.db.add(DesignReviewToken(design_request_id=self.request.id, design_version_id=v2.id,
            token_hash=hashlib.sha256(raw_v2.encode()).hexdigest(), recipient=self.client.email,
            expires_at=datetime.utcnow() + timedelta(days=7)))
        self.request.current_stage = "Client Review"; self.request.status = "Client Review"
        self.db.commit()
        file = SimpleNamespace(content_type="application/pdf", original_name="v2.pdf")
        with patch.object(designs, "notify"), patch.object(designs, "design_file", return_value=(file, Path("v2.pdf"))):
            designs.complete_public_review(self.db, raw_v2, "Approved", "Approved revision")
        self.assertIsNotNone(self.db.query(DesignVersion).filter_by(id=v1_id).first())
        self.db.refresh(v2); self.db.refresh(self.lead)
        self.assertTrue(v2.is_final)
        self.assertEqual(self.lead.status, "Converted")

    def test_assigned_designer_can_delete_unsubmitted_version(self):
        version_id, document_id = self.version.id, self.version.document_id
        self.version.status = "Draft"
        self.request.current_stage = "Concept Design"
        self.request.status = "Concept Design"
        self.db.query(DesignReviewToken).delete()
        self.db.commit()
        designs.delete_version(version_id, self.designer, self.db)
        self.assertIsNone(self.db.query(DesignVersion).filter_by(id=version_id).first())
        self.assertIsNone(self.db.query(BusinessDocument).filter_by(id=document_id).first())
        self.db.refresh(self.request)
        self.assertEqual(self.request.current_stage, "Assigned")

    def test_client_review_page_embeds_image_directly(self):
        file = SimpleNamespace(content_type="image/png", original_name="concept.png")
        page = designs.review_page(self.raw_token, self.request, self.version, file)
        self.assertIn(f'<img src="/api/design-review/{self.raw_token}/file"', page.body.decode())
        self.assertIn("Approve Design", page.body.decode())

    def test_full_payment_closes_design_client_and_lead(self):
        invoice = Invoice(invoice_number="INV-TEST", client_id=self.client.id, amount=100,
            paid_amount=0, balance_due=100, status="Sent", sent_at=datetime.utcnow())
        self.db.add(invoice); self.db.commit()
        invoices.record_payment(invoice.id, invoices.PaymentPayload(amount=100,
            payment_method="Bank Transfer"), self.finance, self.db)
        self.db.refresh(self.client); self.db.refresh(self.lead); self.db.refresh(invoice)
        self.assertEqual(invoice.status, "Paid")
        self.assertEqual(self.client.workflow_stage, "Closed Client")
        self.assertEqual(self.lead.status, "Converted")

    def test_design_quotation_acceptance_generates_invoice(self):
        self.request.approved_at = datetime.utcnow()
        quote = ClientQuotation(client_id=self.client.id, design_request_id=self.request.id,
            sales_executive_id=self.sales.id, quotation_number="QT-TEST", amount=118,
            subtotal=100, gst_amount=18, discount=0, status="Accepted")
        self.db.add(quote); self.db.flush()
        self.db.add(QuotationLineItem(quotation_id=quote.id, service="Booth Pictures / Design",
            quantity=1, unit="Unit", unit_price=100, discount=0, gst_rate=18,
            tax_amount=18, line_total=118))
        self.db.commit()
        quotations.convert_accepted_quote(self.db, quote, self.sales)
        self.db.commit()
        invoice = self.db.query(Invoice).filter_by(quotation_id=quote.id).first()
        self.assertIsNotNone(invoice)
        self.assertEqual(invoice.status, "Generated")
        self.assertEqual(float(invoice.balance_due), 118)
        self.assertEqual(self.client.workflow_stage, "Invoice")

    def test_design_quotation_status_synchronizes_originating_lead(self):
        quote = ClientQuotation(client_id=self.client.id, design_request_id=self.request.id,
            sales_executive_id=self.sales.id, quotation_number="QT-SYNC", amount=100,
            subtotal=100, status="Draft")
        self.db.add(quote); self.db.commit()
        quotations.sync_design_lead(self.db, quote, "Pending Approval")
        self.assertEqual(self.lead.status, "Design Approved")
        quotations.sync_design_lead(self.db, quote, "Negotiation")
        self.assertEqual(self.lead.status, "Design Approved")
        quotations.sync_design_lead(self.db, quote, "Accepted")
        self.assertEqual(self.lead.status, "Design Approved")

    def test_quotation_list_serializer_uses_client_contact_field(self):
        self.client.contact_person = "Asha Mehta"
        quote = ClientQuotation(client_id=self.client.id, design_request_id=self.request.id,
            sales_executive_id=self.sales.id, quotation_number="QT-SERIALIZE", amount=100,
            subtotal=100, status="Draft")
        self.db.add(quote); self.db.commit()
        result = quotations.serialize(self.db, quote)
        self.assertEqual(result["client_contact"], "Asha Mehta")
        self.assertEqual(result["company_name"], "Acme")

    def test_negotiation_requires_and_records_business_details(self):
        quote = ClientQuotation(client_id=self.client.id, design_request_id=self.request.id,
            sales_executive_id=self.sales.id, quotation_number="QT-NEGOTIATION", amount=100,
            subtotal=100, status="Sent")
        self.db.add(quote); self.db.commit()
        result = quotations.negotiate(quote.id, quotations.NegotiationPayload(
            summary="Client reviewed the commercial scope",
            agreed_terms="Keep the approved design and revise delivery timing",
            next_follow_up=datetime.utcnow() + timedelta(days=1)), self.sales, self.db)
        self.assertEqual(result["status"], "Negotiation")
        detail = quotations.serialize(self.db, quote, True)
        self.assertIn("Discussion: Client reviewed", detail["history"][0]["comments"])
        self.assertIn("Agreed terms:", detail["history"][0]["comments"])


if __name__ == "__main__": unittest.main()
