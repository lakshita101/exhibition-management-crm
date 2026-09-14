import re

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_role
from app.models import Lead, LeadActivity, LeadAttachment, User
from app.storage import exists, file_response

router = APIRouter(prefix="/api/sales-files", tags=["Sales Files"])
ROLES = ["Sales Executive", "Sales Manager"]
NAMESPACE = "lead_uploads"
PREVIEW_TYPES = {"application/pdf", "image/jpeg", "image/png", "image/webp"}


def lead_scope(user: User, historical_owner_column):
    if user.role.name != "Sales Executive":
        return None
    return or_(Lead.assigned_to == user.id, historical_owner_column == user.id)


def scoped_query(db: Session, user: User):
    query = db.query(LeadAttachment, Lead, User).join(Lead, Lead.id == LeadAttachment.lead_id).outerjoin(User, User.id == LeadAttachment.uploaded_by)
    scope = lead_scope(user, LeadAttachment.uploaded_by)
    if scope is not None:
        query = query.filter(scope)
    return query


def scoped_meeting_query(db: Session, user: User):
    query = (db.query(LeadActivity, Lead, User).join(Lead, Lead.id == LeadActivity.lead_id)
             .outerjoin(User, User.id == LeadActivity.actor_id)
             .filter(LeadActivity.activity_type.ilike("%meeting%")))
    scope = lead_scope(user, LeadActivity.actor_id)
    if scope is not None:
        query = query.filter(scope)
    return query


def meeting_parts(description: str | None):
    value = (description or "").strip()
    timestamp = re.search(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)$", value)
    entered_time = timestamp.group(1) if timestamp else None
    notes = value[:timestamp.start()].strip(" ·") if timestamp else value.strip(" ·")
    return notes or "No meeting notes were recorded.", entered_time


@router.get("")
def list_sales_files(search: str | None = None, category: str | None = None,
                     lead_id: int | None = None,
                     user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    query = scoped_query(db, user)
    meeting_query = scoped_meeting_query(db, user)
    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter(or_(LeadAttachment.original_name.ilike(pattern), Lead.lead_code.ilike(pattern),
                                 Lead.company_name.ilike(pattern), Lead.contact_person.ilike(pattern)))
        meeting_query = meeting_query.filter(or_(LeadActivity.description.ilike(pattern), Lead.lead_code.ilike(pattern),
                                                  Lead.company_name.ilike(pattern), Lead.contact_person.ilike(pattern)))
    if category and category != "Meeting Details":
        query = query.filter(LeadAttachment.category == category)
        meeting_query = meeting_query.filter(LeadActivity.id == -1)
    elif category == "Meeting Details":
        query = query.filter(LeadAttachment.id == -1)
    if lead_id:
        query = query.filter(Lead.id == lead_id)
        meeting_query = meeting_query.filter(Lead.id == lead_id)
    rows = [{"id": f"file-{attachment.id}", "attachment_id": attachment.id, "record_type": "file",
             "name": attachment.original_name, "category": attachment.category,
             "content_type": attachment.content_type, "size_bytes": attachment.size_bytes,
             "lead_id": lead.id, "lead_code": lead.lead_code, "company_name": lead.company_name,
             "contact_person": lead.contact_person, "uploaded_by": uploader.name if uploader else "Former user",
             "created_at": attachment.created_at, "can_preview": attachment.content_type in PREVIEW_TYPES,
             "notes": None, "meeting_at": None}
            for attachment, lead, uploader in query.all()]
    for activity, lead, actor in meeting_query.all():
        notes, meeting_at = meeting_parts(activity.description)
        rows.append({"id": f"meeting-{activity.id}", "attachment_id": None, "record_type": "meeting",
                     "name": "Meeting details", "category": "Meeting Details", "content_type": None,
                     "size_bytes": None, "lead_id": lead.id, "lead_code": lead.lead_code,
                     "company_name": lead.company_name, "contact_person": lead.contact_person,
                     "uploaded_by": actor.name if actor else "Former user", "created_at": activity.created_at,
                     "can_preview": False, "notes": notes, "meeting_at": meeting_at})
    return sorted(rows, key=lambda row: row["created_at"], reverse=True)


@router.get("/options")
def sales_file_options(user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    rows = scoped_query(db, user).all()
    meeting_rows = scoped_meeting_query(db, user).all()
    all_leads = {lead.id: lead for _record, lead, _actor in [*rows, *meeting_rows]}
    categories = {attachment.category for attachment, _lead, _uploader in rows}
    if meeting_rows:
        categories.add("Meeting Details")
    return {"categories": sorted(categories),
            "leads": [{"id": lead.id, "code": lead.lead_code, "name": lead.company_name, "contact_person": lead.contact_person}
                      for lead in sorted(all_leads.values(), key=lambda item: ((item.contact_person or "").lower(), item.company_name.lower()))]}


@router.get("/{attachment_id}/file")
def sales_file(attachment_id: int, download: bool = Query(False),
               user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    result = scoped_query(db, user).filter(LeadAttachment.id == attachment_id).first()
    if not result:
        raise HTTPException(status_code=404, detail="Sales file not found")
    attachment = result[0]
    if not exists(NAMESPACE, attachment.stored_name):
        raise HTTPException(status_code=404, detail="Sales file not found")
    return file_response(NAMESPACE, attachment.stored_name, attachment.content_type,
                         attachment.original_name, inline=not download)
