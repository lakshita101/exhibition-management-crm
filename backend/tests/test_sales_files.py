import asyncio
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Lead, LeadActivity, LeadAttachment, Role, User
from app.routers import sales_files
from app.routers import leads


class Upload:
    filename = "new-meeting-notes.pdf"
    content_type = "application/pdf"

    async def read(self):
        return b"%PDF-new-meeting-notes"


def fixture_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    executive_role = Role(name="Sales Executive")
    manager_role = Role(name="Sales Manager")
    db.add_all([executive_role, manager_role]); db.flush()
    executive = User(name="Sales One", email="one@example.com", password_hash="x", role=executive_role)
    other = User(name="Sales Two", email="two@example.com", password_hash="x", role=executive_role)
    manager = User(name="Manager", email="manager@example.com", password_hash="x", role=manager_role)
    db.add_all([executive, other, manager]); db.flush()
    own_lead = Lead(lead_code="LEAD-ONE", company_name="Acme", assigned_to=executive.id, created_by=executive.id)
    other_lead = Lead(lead_code="LEAD-TWO", company_name="Beacon", assigned_to=other.id, created_by=other.id)
    db.add_all([own_lead, other_lead]); db.flush()
    own_file = LeadAttachment(lead_id=own_lead.id, uploaded_by=executive.id, original_name="brief.pdf",
                              stored_name="brief-key.pdf", content_type="application/pdf", size_bytes=10, category="Brief")
    other_file = LeadAttachment(lead_id=other_lead.id, uploaded_by=other.id, original_name="meeting.pdf",
                                stored_name="meeting-key.pdf", content_type="application/pdf", size_bytes=12, category="Meeting Notes")
    db.add_all([own_file, other_file]); db.commit()
    return db, executive, manager, own_file, other_file


def test_executive_sees_assigned_and_uploaded_files_and_can_filter():
    db, executive, _manager, own_file, _other_file = fixture_db()
    rows = sales_files.list_sales_files(None, None, None, executive, db)
    assert [row["id"] for row in rows] == [f"file-{own_file.id}"]
    assert rows[0]["lead_code"] == "LEAD-ONE"
    assert rows[0]["category"] == "Brief"
    assert sales_files.list_sales_files("Beacon", None, None, executive, db) == []
    assert sales_files.list_sales_files(None, "Meeting Notes", None, executive, db) == []
    db.close()


def test_existing_upload_remains_visible_after_lead_is_reassigned():
    db, executive, _manager, own_file, _other_file = fixture_db()
    lead = db.query(Lead).filter(Lead.id == own_file.lead_id).one()
    replacement = db.query(User).filter(User.email == "two@example.com").one()
    lead.assigned_to = replacement.id
    db.commit()
    rows = sales_files.list_sales_files(None, None, None, executive, db)
    assert [row["id"] for row in rows] == [f"file-{own_file.id}"]
    db.close()


def test_executive_sees_all_history_for_assigned_lead_and_own_history_after_reassignment():
    db, executive, _manager, own_file, other_file = fixture_db()
    other = db.query(User).filter(User.email == "two@example.com").one()
    assigned_activity = LeadActivity(lead_id=own_file.lead_id, actor_id=other.id, activity_type="Meeting",
                                     description="Recorded by another executive · 2026-09-14T11:00")
    own_historical_activity = LeadActivity(lead_id=other_file.lead_id, actor_id=executive.id, activity_type="Meeting",
                                           description="Personally recorded before reassignment · 2026-09-13T10:00")
    db.add_all([assigned_activity, own_historical_activity]); db.commit()
    rows = sales_files.list_sales_files(None, "Meeting Details", None, executive, db)
    assert {row["notes"] for row in rows} == {
        "Recorded by another executive", "Personally recorded before reassignment"
    }
    db.close()


def test_unassigned_lead_file_from_another_executive_is_not_visible():
    db, executive, _manager, _own_file, other_file = fixture_db()
    lead = db.query(Lead).filter(Lead.id == other_file.lead_id).one()
    lead.assigned_to = None
    db.commit()
    rows = sales_files.list_sales_files(None, None, None, executive, db)
    assert {row["id"] for row in rows} == {f"file-{_own_file.id}"}
    db.close()


def test_new_funnel_upload_appears_in_sales_files_with_its_category():
    db, executive, _manager, own_file, _other_file = fixture_db()
    with patch.object(leads, "write_bytes"), patch.object(leads, "register_external_document"):
        created = asyncio.run(leads.upload_attachment(own_file.lead_id, Upload(), "Meeting Notes", executive, db))
    rows = sales_files.list_sales_files("new-meeting", "Meeting Notes", own_file.lead_id, executive, db)
    assert [row["id"] for row in rows] == [f"file-{created['id']}"]
    assert rows[0]["category"] == "Meeting Notes"
    db.close()


def test_manager_sees_team_files_and_file_endpoint_supports_preview_and_download():
    db, _executive, manager, own_file, other_file = fixture_db()
    rows = sales_files.list_sales_files(None, None, None, manager, db)
    assert {row["id"] for row in rows} == {f"file-{own_file.id}", f"file-{other_file.id}"}
    options = sales_files.sales_file_options(manager, db)
    assert options["categories"] == ["Brief", "Meeting Notes"]
    with patch.object(sales_files, "exists", return_value=True), patch.object(sales_files, "file_response", return_value="response") as response:
        assert sales_files.sales_file(own_file.id, False, manager, db) == "response"
        response.assert_called_once_with("lead_uploads", "brief-key.pdf", "application/pdf", "brief.pdf", inline=True)
    db.close()


def test_historical_meeting_details_are_returned_with_notes_and_entered_time():
    db, executive, manager, own_file, _other_file = fixture_db()
    lead = db.query(Lead).filter(Lead.id == own_file.lead_id).one()
    lead.is_archived = True
    meeting = LeadActivity(lead_id=lead.id, actor_id=executive.id, activity_type="Meeting",
                           description="Client requires a premium 3-side-open exhibition booth · 2026-09-14T15:30")
    db.add(meeting); db.commit()
    rows = sales_files.list_sales_files("premium 3-side-open", "Meeting Details", None, manager, db)
    assert len(rows) == 1
    assert rows[0]["record_type"] == "meeting"
    assert rows[0]["notes"] == "Client requires a premium 3-side-open exhibition booth"
    assert rows[0]["meeting_at"] == "2026-09-14T15:30"
    assert rows[0]["contact_person"] is None
    options = sales_files.sales_file_options(manager, db)
    assert "Meeting Details" in options["categories"]
    assert sales_files.meeting_parts(" · 2026-08-20T17:04") == ("No meeting notes were recorded.", "2026-08-20T17:04")
    assert sales_files.meeting_parts("·") == ("No meeting notes were recorded.", None)
    db.close()
