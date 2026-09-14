import hashlib
import asyncio
import json
import os
import tempfile
import unittest
from io import BytesIO
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app import storage
from b2_fakes import MemoryB2Client
from app.rbac import ROLE_PERMISSIONS
from app.models import (BusinessDocument, Client, ClientQuotation, DesignRequest,
                        DesignFeedback, DesignReviewToken, DesignTask, DesignVersion, DocumentVersion, Invoice, Lead, LeadAttachment,
                        QuotationAttachment, QuotationLineItem, Role, SystemAuditEvent, SystemSetting, User)
from app.routers import clients, designs, invoices, leads, quotations, reports
from app.routers.governance import encrypt_setting, public_branding, serialize_audit_event
from app.settings_service import smtp_settings, validate_password, whatsapp_settings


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

    def test_create_client_defaults_to_active_status(self):
        self.assertIn("clients.create", ROLE_PERMISSIONS["Sales Executive"])
        payload = clients.ClientCreate(company_name="New Booth Client", contact_person="Riya",
            email="riya@example.com", phone="919876543210")
        self.assertEqual(payload.status, "Active")
        created = clients.create_client(payload, self.sales, self.db)
        self.assertEqual(created["client_type"], "Booth Client")
        self.assertEqual(created["workflow_stage"], "Booth Client Created")
        self.assertEqual(created["account_manager_id"], self.sales.id)

    def test_quotation_list_filters_design_and_booth_clients(self):
        booth_client = Client(client_code="CLIENT-BOOTH", company_name="Booth Company",
                              email="booth@example.com", client_type="Booth Client", assigned_to=self.sales.id)
        self.db.add(booth_client); self.db.flush()
        self.db.add_all([
            ClientQuotation(client_id=self.client.id, design_request_id=self.request.id,
                            sales_executive_id=self.sales.id, quotation_number="QT-DESIGN", status="Draft"),
            ClientQuotation(client_id=booth_client.id, sales_executive_id=self.sales.id,
                            quotation_number="QT-BOOTH", status="Draft"),
        ])
        self.db.commit()
        design = quotations.list_quotes(client_type="Design Client", status_filter=None, user=self.sales, db=self.db)
        booth = quotations.list_quotes(client_type="Booth Client", status_filter=None, user=self.sales, db=self.db)
        self.assertEqual([row["quote_number"] for row in design], ["QT-DESIGN"])
        self.assertEqual([row["quote_number"] for row in booth], ["QT-BOOTH"])

    def test_required_delivery_date_rejects_past_and_accepts_today(self):
        values = dict(open_sides=1, design_requirements="Layout", client_objectives="Launch")
        with self.assertRaises(ValidationError) as invalid:
            designs.BriefPayload(**values, required_delivery_date=date.today() - timedelta(days=1))
        self.assertIn("today or a future date", str(invalid.exception))
        valid = designs.BriefPayload(**values, required_delivery_date=date.today())
        self.assertEqual(valid.required_delivery_date, date.today())

    def test_sales_brief_and_same_file_flow_into_design_request(self):
        lead = Lead(company_name="Brief Client", email="brief-client@example.com", assigned_to=self.sales.id,
                    created_by=self.sales.id, status="Meeting Scheduled")
        self.db.add(lead); self.db.commit()
        values = dict(open_sides=2, design_requirements="Island booth", client_objectives="Launch product",
                      required_delivery_date=date.today(), counters=2, reception_desk=True)
        with patch.object(leads, "write_bytes") as write, patch.object(leads, "register_external_document"):
            result = leads.save_lead_brief(lead.id, json.dumps(values, default=str), self.sales, self.db)
        self.assertEqual(lead.status, "Brief")
        expected_brief_name = f"{lead.lead_code or f'LEAD-{lead.id:06d}'}-Brief.pdf"
        self.assertEqual(result["file"]["name"], expected_brief_name)
        attachment = self.db.query(LeadAttachment).filter_by(id=lead.brief_attachment_id).one()
        write.assert_called_once()
        generated = write.call_args.args[2]
        self.assertTrue(generated.startswith(b"%PDF-1.4"))
        self.assertIn(b"Island booth", generated)
        self.assertEqual(attachment.category, "Brief")

        created = designs.create_from_lead(lead.id, designs.DesignRequestCreate(), self.sales, self.db)
        request = self.db.query(DesignRequest).filter_by(id=created["id"]).one()
        self.assertEqual(lead.status, "Design Request")
        self.assertEqual(request.current_stage, "Brief Received")
        self.assertEqual(request.design_requirements, "Island booth")
        self.assertEqual(request.client_objectives, "Launch product")
        self.assertEqual(created["brief_file"]["id"], attachment.id)
        self.assertEqual(created["brief_file"]["name"], expected_brief_name)

        marker = object()
        with patch.object(designs, "exists", return_value=True), patch.object(designs, "file_response", return_value=marker) as response:
            self.assertIs(designs.brief_file(request.id, False, self.designer, self.db), marker)
        response.assert_called_once_with("lead_uploads", attachment.stored_name, attachment.content_type, attachment.original_name, inline=True)
        with self.assertRaises(HTTPException) as read_only:
            designs.save_brief(request.id, designs.BriefPayload(**values), self.designer, self.db)
        self.assertEqual(read_only.exception.status_code, 409)
        self.assertIn("read-only", read_only.exception.detail)
        self.assertEqual(request.design_requirements, "Island booth")

    def test_created_lead_is_always_assigned_to_authenticated_sales_executive(self):
        other = User(name="Other Sales", email="other-sales@example.com", password_hash="x", role_id=self.sales.role_id)
        self.db.add(other); self.db.commit()
        payload = leads.LeadCreate(company_name="Creator Owned", contact_person="Riya",
            email="creator-owned@example.com", mobile_number="919876543211", country="India",
            city="Delhi", industry="Events", lead_source="Website", priority="Medium",
            status="New", expected_revenue=1000,
            follow_up_date=datetime.now() + timedelta(days=1), notes="Created in my workspace",
            assigned_executive_id=other.id)
        created = leads.create_lead(payload, self.sales, self.db)
        self.assertEqual(created.assigned_executive_id, self.sales.id)
        self.assertEqual(created.assigned_executive, self.sales.name)
        self.assertEqual(created.status, "Assigned")

    def test_primary_designer_controls_subtasks_and_internal_review_waits_for_completion(self):
        second = User(name="Second Designer", email="second@example.com", password_hash="x", role_id=self.designer.role_id)
        self.db.add(second); self.db.flush()
        self.request.assigned_designer_id = self.designer.id
        self.request.current_stage = "Concept Design"
        self.request.status = "Concept Design"
        self.db.commit()
        payload = designs.TaskPayload(title="3D Render", description="Render the approved concept",
            assigned_to=second.id, deadline=datetime.utcnow() + timedelta(days=1))
        detail = designs.create_task(self.request.id, payload, self.designer, self.db)
        task_id = detail["tasks"][0]["id"]
        self.assertEqual(detail["task_progress"]["open"], 1)
        with self.assertRaises(HTTPException) as blocked:
            designs.internal_review(self.request.id, designs.FeedbackPayload(feedback="Reviewed"), self.designer, self.db)
        self.assertEqual(blocked.exception.status_code, 409)
        task_document = BusinessDocument(name="3D Render task", document_type="Booth Design",
            related_module="Design Task", related_record_id=task_id, uploaded_by=second.id,
            client_id=self.client.id, current_version=1)
        self.db.add(task_document); self.db.flush()
        self.db.add(DocumentVersion(document_id=task_document.id, version_number=1,
            original_name="render.pdf", stored_name="task-render-test.pdf", content_type="application/pdf",
            extension=".pdf", size_bytes=10, uploaded_by=second.id))
        self.db.commit()
        submitted = designs.task_status(self.request.id, task_id, designs.TaskStatusPayload(status="Submitted"), second, self.db)
        self.assertEqual(submitted["tasks"][0]["status"], "Submitted")
        completed = designs.review_task(self.request.id, task_id,
            designs.TaskReviewPayload(decision="Accept"), self.designer, self.db)
        self.assertEqual(completed["task_progress"]["percent"], 100)
        reviewed = designs.internal_review(self.request.id, designs.FeedbackPayload(feedback="All task outputs reviewed"), self.designer, self.db)
        self.assertEqual(reviewed["current_stage"], "Internal Review")
        self.assertEqual(reviewed["versions"][0]["files"][0]["filename"], "render.pdf")

    def test_primary_designer_requests_task_changes_and_assignee_resubmits(self):
        second = User(name="Task Designer", email="task-designer@example.com", password_hash="x", role_id=self.designer.role_id)
        self.db.add(second); self.db.flush()
        self.request.assigned_designer_id = self.designer.id
        self.request.current_stage = "Concept Design"; self.request.status = "Concept Design"
        detail = designs.create_task(self.request.id, designs.TaskPayload(title="Artwork", assigned_to=second.id,
            deadline=datetime.utcnow() + timedelta(days=1)), self.designer, self.db)
        task_id = detail["tasks"][0]["id"]
        document = BusinessDocument(name="Artwork", document_type="Booth Design", related_module="Design Task",
            related_record_id=task_id, uploaded_by=second.id, client_id=self.client.id, current_version=1)
        self.db.add(document); self.db.flush()
        self.db.add(DocumentVersion(document_id=document.id, version_number=1, original_name="artwork.pdf",
            stored_name="artwork.pdf", content_type="application/pdf", extension=".pdf", size_bytes=10,
            uploaded_by=second.id)); self.db.commit()
        designs.task_status(self.request.id, task_id, designs.TaskStatusPayload(status="Submitted"), second, self.db)
        changed = designs.review_task(self.request.id, task_id,
            designs.TaskReviewPayload(decision="Request Changes", feedback="Increase the logo size"), self.designer, self.db)
        self.assertEqual(changed["tasks"][0]["status"], "Changes Requested")
        self.assertEqual(changed["tasks"][0]["review_feedback"], "Increase the logo size")
        revised = designs.task_status(self.request.id, task_id, designs.TaskStatusPayload(status="In Progress"), second, self.db)
        self.assertEqual(revised["tasks"][0]["status"], "In Progress")
        resubmitted = designs.task_status(self.request.id, task_id, designs.TaskStatusPayload(status="Submitted"), second, self.db)
        self.assertEqual(resubmitted["tasks"][0]["status"], "Submitted")

    def test_review_email_contains_secure_link_and_attachment(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "design.pdf"
            path.write_bytes(b"%PDF-1.4 test")
            file = SimpleNamespace(content_type="application/pdf", original_name="design.pdf")
            with patch.dict("os.environ", {"SMTP_HOST":"smtp.test", "SMTP_FROM_EMAIL":"crm@example.com"}, clear=False), \
                 patch.object(designs, "read_bytes", return_value=path.read_bytes()), \
                 patch.object(designs.smtplib, "SMTP_SSL", FakeSmtp):
                designs.send_design_review_email("client@example.com", "Acme", "DESIGN-TEST", 1, "https://crm.test/review/token", file, path.name)
        message = FakeSmtp.sent
        self.assertIn("Here’s your design for review", message["Subject"])
        self.assertIn("https://crm.test/review/token", message.get_body(preferencelist=("plain",)).get_content())
        self.assertEqual(message.iter_attachments().__next__().get_filename(), "design.pdf")

    def test_client_review_package_combines_ordered_pdfs_and_images(self):
        from PIL import Image
        from PyPDF2 import PdfReader, PdfWriter
        with tempfile.TemporaryDirectory() as folder:
            client = MemoryB2Client()
            sources = [("Floor Plan", ".pdf"), ("3D Render", ".pdf"), ("2D Layout", ".png"), ("Artwork", ".pdf")]
            document_ids = []
            for index, (title, extension) in enumerate(sources, start=1):
                task = DesignTask(design_request_id=self.request.id, title=title, assigned_to=self.designer.id,
                    deadline=datetime.utcnow() + timedelta(days=1), status="Completed", created_by=self.designer.id)
                self.db.add(task); self.db.flush()
                document = BusinessDocument(name=title, document_type="Booth Design", related_module="Design Task",
                    related_record_id=task.id, uploaded_by=self.designer.id, client_id=self.client.id, current_version=1)
                self.db.add(document); self.db.flush(); document_ids.append(document.id)
                stored = f"source-{index}{extension}"; path = Path(folder) / stored
                if extension == ".png":
                    Image.new("RGB", (80, 60), "blue").save(path)
                    content_type = "image/png"
                else:
                    writer = PdfWriter(); writer.add_blank_page(width=100 + index, height=200); writer.write(path)
                    content_type = "application/pdf"
                client.objects[(os.environ["B2_BUCKET_NAME"], storage._key("document_storage", stored))] = path.read_bytes()
                self.db.add(DocumentVersion(document_id=document.id, version_number=1, original_name=f"{title}{extension}",
                    stored_name=stored, content_type=content_type, extension=extension, size_bytes=path.stat().st_size,
                    uploaded_by=self.designer.id))
            package = DesignVersion(design_request_id=self.request.id, version_number=2, label="Task package",
                document_id=document_ids[0], extra_document_ids=json.dumps(document_ids[1:]), status="Draft", uploaded_by=self.designer.id)
            self.db.add(package); self.db.commit()
            with patch.object(storage, "_client", return_value=client):
                combined, combined_path = designs.ensure_client_review_package(self.db, self.request, package, self.designer)
                self.assertEqual(combined.content_type, "application/pdf")
                self.assertEqual(len(PdfReader(BytesIO(storage.read_bytes("document_storage", combined_path))).pages), 4)
                serialized = designs.serialize_version(self.db, package)
                self.assertEqual(serialized["files"][0]["filename"], "DESIGN-TEST-V2-Client-Review.pdf")
                self.assertEqual({item["filename"] for item in serialized["files"][1:]}, {f"{title}{extension}" for title, extension in sources})

    def test_audit_event_is_serialized_as_business_information(self):
        event = SystemAuditEvent(log_code="AUD-TEST", user_email=self.sales.email, occurred_at=datetime.utcnow(),
            module="Design", action="POST /api/designs/12/send-client", old_value=json.dumps({"status":"Internal Review"}),
            new_value=json.dumps({"company_name":"Acme", "request":"DESIGN-TEST", "status":"Client Review", "comments":"Ready"}),
            status="Success")
        self.db.add(event); self.db.commit()
        item = serialize_audit_event(event, self.sales.name)
        self.assertEqual(item["company_name"], "Acme")
        self.assertEqual(item["record_number"], "DESIGN-TEST")
        self.assertEqual(item["performed_by"], "Sales")
        self.assertEqual(item["reason_comments"], "Ready")
        self.assertNotIn("/api/", item["action"])

    def test_report_audit_hides_route_and_shows_business_outcome(self):
        event = SystemAuditEvent(log_code="AUD-REPORT", user_email=self.sales.email, occurred_at=datetime.utcnow(),
            module="Reports", action="POST /api/reports/run", old_value=None,
            new_value=json.dumps({"path": "/api/reports/run"}), status="Success")
        self.db.add(event); self.db.commit()
        item = serialize_audit_event(event, self.sales.name)
        self.assertEqual(item["action"], "Report Generated")
        self.assertEqual(item["new_value_display"], "Report generated successfully")
        self.assertEqual(item["record_number"], "—")
        self.assertNotIn("/api/", json.dumps(item, default=str))

    def test_audit_payload_only_exposes_allowlisted_business_fields(self):
        event = SystemAuditEvent(log_code="AUD-SAFE", user_email=self.sales.email, occurred_at=datetime.utcnow(),
            module="Design", action="Updated design", old_value=None,
            new_value=json.dumps({"company_name": "Acme", "status": "Approved", "path": "/api/designs/12",
                                  "user_id": 99, "database_field": "design_request_id"}), status="Success")
        self.db.add(event); self.db.commit()
        item = serialize_audit_event(event, self.sales.name)
        self.assertIn("Company Name: Acme", item["new_value_display"])
        self.assertIn("Status: Approved", item["new_value_display"])
        self.assertNotIn("/api/", json.dumps(item, default=str))
        self.assertNotIn("database_field", json.dumps(item, default=str))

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
        self.assertEqual(self.request.status, "Completed")
        self.assertIsNotNone(self.request.completed_at)
        self.assertEqual(self.client.workflow_stage, "Design Approved")
        self.assertEqual(self.request.current_stage, "Client Approval")
        self.assertTrue(self.version.is_final)

    def test_design_reports_include_completed_client_design(self):
        self.decide("Approved", "Looks good")
        result = reports.run_report(self.db, self.designer, "completed-designs", {})
        self.assertEqual(result["row_count"], 1)
        self.assertEqual(result["rows"][0]["reference"], "DESIGN-TEST")
        self.assertEqual(result["metrics"][1], {"label": "Completed", "value": 1})

    def test_design_completed_tasks_report_uses_design_tasks(self):
        task = DesignTask(design_request_id=self.request.id, title="3D Render",
            assigned_to=self.designer.id, deadline=datetime.utcnow() + timedelta(days=1),
            status="Completed", completed_at=datetime.utcnow(), created_by=self.designer.id)
        self.db.add(task); self.db.flush(); task.task_code = f"DESIGN-TASK-{task.id:06d}"
        self.db.commit()
        result = reports.run_report(self.db, self.designer, "completed-tasks", {})
        self.assertEqual(result["row_count"], 1)
        self.assertEqual(result["rows"][0]["reference"], task.task_code)
        self.assertEqual(result["rows"][0]["design_request"], "DESIGN-TEST")

    def test_admin_runtime_settings_drive_live_consumers(self):
        values = [
            SystemSetting(key="branding.primary_color", category="Branding", value_json=json.dumps("#123456")),
            SystemSetting(key="tax.gst_rate", category="Finance", value_json=json.dumps(12)),
            SystemSetting(key="finance.currency", category="Finance", value_json=json.dumps("EUR")),
            SystemSetting(key="regional.timezone", category="Regional", value_json=json.dumps("Europe/Paris")),
            SystemSetting(key="email.smtp_host", category="Email", value_json=json.dumps("smtp.runtime.test")),
            SystemSetting(key="email.smtp_port", category="Email", value_json=json.dumps(2525)),
            SystemSetting(key="email.smtp_username", category="Email", value_json=json.dumps("runtime@example.com")),
            SystemSetting(key="email.smtp_password", category="Email", value_json=encrypt_setting("smtp-secret"), is_sensitive=True),
            SystemSetting(key="whatsapp.phone_number_id", category="WhatsApp", value_json=json.dumps("phone-runtime")),
            SystemSetting(key="whatsapp.access_token", category="WhatsApp", value_json=encrypt_setting("wa-secret"), is_sensitive=True),
            SystemSetting(key="security.password_policy", category="Security", value_json=json.dumps({
                "minimum_length": 12, "require_uppercase": True, "require_number": True, "require_special": True,
            })),
        ]
        self.db.add_all(values); self.db.commit()
        public = public_branding(self.db)["data"]
        self.assertEqual(public["primary_color"], "#123456")
        self.assertEqual(public["gst_rate"], 12)
        self.assertEqual(public["currency"], "EUR")
        self.assertEqual(public["timezone"], "Europe/Paris")
        with patch.dict("os.environ", {"EMAIL_API_PROVIDER":"gmail", "EMAIL_API_ACCESS_TOKEN":"oauth-secret"}):
            self.assertEqual(smtp_settings(self.db)["host"], "https://gmail.googleapis.com/gmail/v1/users/me/messages/send")
            self.assertEqual(smtp_settings(self.db)["password"], "oauth-secret")
        self.assertEqual(whatsapp_settings(self.db)["phone_id"], "phone-runtime")
        self.assertEqual(whatsapp_settings(self.db)["access_token"], "wa-secret")
        with self.assertRaisesRegex(ValueError, "at least 12 characters"):
            validate_password(self.db, "Short1!")
        self.assertEqual(validate_password(self.db, "LongPassword1!"), "LongPassword1!")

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

    def test_design_quotation_snapshots_the_selected_leads_approved_file(self):
        with tempfile.TemporaryDirectory() as documents, tempfile.TemporaryDirectory() as attachments:
            source = Path(documents) / "approved-design.pdf"
            source.write_bytes(b"%PDF approved Acme design")
            document = self.version.document
            document.related_module = "Design Request"
            document.related_record_id = self.request.id
            document.current_version = 1
            self.db.add(DocumentVersion(document_id=document.id, version_number=1,
                original_name="Acme-approved.pdf", stored_name=source.name,
                content_type="application/pdf", extension=".pdf", size_bytes=source.stat().st_size,
                uploaded_by=self.designer.id))
            self.version.is_final = True
            self.version.is_locked = True
            self.request.final_version_id = self.version.id
            self.request.approved_at = datetime.utcnow()
            quote = ClientQuotation(client_id=self.client.id, design_request_id=self.request.id,
                sales_executive_id=self.sales.id, quotation_number="QT-AUTO-ATTACH", status="Draft")
            self.db.add(quote); self.db.flush()
            client = MemoryB2Client({
                (os.environ["B2_BUCKET_NAME"], storage._key("document_storage", source.name)): source.read_bytes()
            })
            with patch.object(storage, "_client", return_value=client):
                quotations.attach_approved_design(self.db, quote, self.request, self.sales)
                self.db.flush()
            linked = self.db.query(QuotationAttachment).filter_by(quotation_id=quote.id).one()
            self.assertEqual(linked.original_name, "Acme-approved.pdf")
            self.assertEqual(client.objects[(os.environ["B2_BUCKET_NAME"], storage._key("quotation_uploads", linked.stored_name))], source.read_bytes())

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

    def test_sales_executive_can_delete_only_a_draft_quotation(self):
        draft = ClientQuotation(client_id=self.client.id, design_request_id=self.request.id,
            sales_executive_id=self.sales.id, quotation_number="QT-DRAFT-DELETE", amount=100,
            subtotal=100, status="Draft")
        self.db.add(draft); self.db.flush()
        self.db.add(QuotationLineItem(quotation_id=draft.id, service="Graphics + Logo",
            quantity=1, unit="Unit", unit_price=100, discount=0, gst_rate=18,
            tax_amount=18, line_total=118))
        self.db.commit()
        draft_id = draft.id
        quotations.delete_quote(draft_id, self.sales, self.db)
        self.assertIsNone(self.db.query(ClientQuotation).filter_by(id=draft_id).first())
        self.assertEqual(self.db.query(QuotationLineItem).filter_by(quotation_id=draft_id).count(), 0)

        approved = ClientQuotation(client_id=self.client.id, design_request_id=self.request.id,
            sales_executive_id=self.sales.id, quotation_number="QT-APPROVED-PROTECTED", status="Approved")
        self.db.add(approved); self.db.commit()
        with self.assertRaises(HTTPException) as blocked:
            quotations.delete_quote(approved.id, self.sales, self.db)
        self.assertEqual(blocked.exception.status_code, 409)
        self.assertIsNotNone(self.db.query(ClientQuotation).filter_by(id=approved.id).first())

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
