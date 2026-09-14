import hashlib
import html
import json
import os
import secrets
from app import email_transport as smtplib
from io import BytesIO
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Literal
from uuid import uuid4

from PIL import Image
from PyPDF2 import PdfReader, PdfWriter

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.database import get_db
from app.dependencies import get_current_user
from app.models import (
    BusinessDocument, Client, DesignFeedback, DesignRequest, DesignReviewToken,
    DesignStageHistory, DesignTask, DesignVersion, DocumentAuditLog,
    DocumentVersion, Exhibition, Lead, LeadActivity, User,
)
from app.settings_service import smtp_settings
from app.config import data_path, external_action_url
from app.config import business_today
from app.storage import delete as delete_file, exists, file_response, materialize, read_bytes, write_bytes
from app.document_files import resolve_document_version
router = APIRouter(prefix="/api/designs", tags=["Design Team"])
public_router = APIRouter(prefix="/api/design-review", tags=["Design Client Review"])
STAGES = ["New Request", "Brief Received", "Assigned", "Concept Design", "Internal Review", "Client Review", "Revision", "Client Approval"]
FILE_TYPES = ["3D Render", "2D Layout", "Floor Plan", "Elevation", "Electrical Drawing", "Production Drawing", "Material Specification", "Artwork", "PDF", "Client Reference Image"]
DESIGN_TASK_TYPES = ["3D Render", "2D Layout", "Floor Plan", "Electrical Drawing", "Artwork", "Elevation", "Production Drawing", "Material Specification", "Other"]
EXTENSIONS = {".pdf", ".docx", ".xlsx", ".jpg", ".jpeg", ".png", ".zip"}
MIME_TYPES = {".pdf":"application/pdf", ".docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".jpg":"image/jpeg", ".jpeg":"image/jpeg", ".png":"image/png", ".zip":"application/zip"}
STORAGE = data_path("document_storage")
MAX_BYTES = 20 * 1024 * 1024


class BriefPayload(BaseModel):
    open_sides: int = Field(ge=1, le=4)
    design_requirements: str = Field(min_length=1)
    branding_requirements: str | None = None
    budget: float | None = Field(default=None, ge=0)
    required_delivery_date: date
    client_objectives: str = Field(min_length=1)
    brand_guidelines: str | None = None
    product_information: str | None = None
    counters: int = Field(default=0, ge=0)
    meeting_rooms: int = Field(default=0, ge=0)
    storage_requirements: str | None = None
    display_units: int = Field(default=0, ge=0)
    tv_led_requirements: str | None = None
    reception_desk: bool = False
    lighting_requirements: str | None = None
    furniture_requirements: str | None = None
    special_structures: str | None = None
    previous_booth_references: str | None = None

    @field_validator("required_delivery_date")
    @classmethod
    def delivery_date_cannot_be_in_the_past(cls, value):
        if value < business_today():
            raise ValueError("Required delivery date must be today or a future date")
        return value


class AssignPayload(BaseModel):
    designer_id: int
    deadline: datetime | None = None


class FeedbackPayload(BaseModel):
    feedback: str = Field(min_length=2)


class TaskPayload(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    description: str | None = None
    assigned_to: int
    deadline: datetime


class TaskStatusPayload(BaseModel):
    status: Literal["Pending", "In Progress", "Submitted"]


class TaskReviewPayload(BaseModel):
    decision: Literal["Accept", "Request Changes"]
    feedback: str | None = None


class DesignRequestCreate(BaseModel):
    exhibition_id: int | None = None
    requirements: str | None = None
    required_delivery_date: date | None = None

    @field_validator("required_delivery_date")
    @classmethod
    def delivery_date_cannot_be_in_the_past(cls, value):
        if value is not None and value < business_today():
            raise ValueError("Required delivery date must be today or a future date")
        return value


def role_name(user):
    return user.role.name


def scoped_query(db: Session, user: User):
    query = db.query(DesignRequest).join(Client, Client.id == DesignRequest.client_id).filter(Client.client_type == "Design Client")
    if role_name(user) in {"Administrator", "Sales Manager", "Managing Director"}:
        return query
    if role_name(user) == "Design Team":
        assigned_subtask = db.query(DesignTask.id).filter(
            DesignTask.design_request_id == DesignRequest.id,
            DesignTask.assigned_to == user.id,
        ).exists()
        return query.filter(or_(DesignRequest.assigned_designer_id == user.id, DesignRequest.assigned_designer_id.is_(None), assigned_subtask))
    if role_name(user) == "Sales Executive":
        return query.filter(DesignRequest.sales_executive_id == user.id)
    return query.filter(False)


def get_request(db, request_id, user):
    row = scoped_query(db, user).filter(DesignRequest.id == request_id).first()
    if not row:
        raise HTTPException(404, "Design request not found")
    return row


def ensure_modify(row, user):
    if role_name(user) in {"Administrator", "Sales Manager"}:
        return
    if role_name(user) == "Design Team" and (row.assigned_designer_id in {None, user.id}):
        return
    if role_name(user) == "Sales Executive" and row.sales_executive_id == user.id and row.current_stage in {"New Request", "Brief Received"}:
        return
    raise HTTPException(403, "You cannot modify this design request")


def add_stage(db, row, stage, user, status_value="Completed", notes=None, deadline=None):
    row.current_stage = stage
    row.status = stage
    db.add(DesignStageHistory(design_request_id=row.id, stage=stage, status=status_value,
        responsible_user_id=user.id, deadline=deadline, notes=notes,
        completed_at=datetime.utcnow() if status_value == "Completed" else None))


def notify(db, recipient_id, row, title, message, key):
    from app.routers.notifications import create_notification
    # Design assignments and stage changes are internal CRM alerts. The only
    # client-facing email in this workflow is sent explicitly by send-client.
    create_notification(
        db, recipient_id, "System Alert", title, message, "Design Request",
        row.id, "/designs", key, deliver_email=False,
    )


def version_document_ids(version):
    try:
        extras = [int(value) for value in json.loads(version.extra_document_ids or "[]")]
    except (TypeError, ValueError, json.JSONDecodeError):
        extras = []
    return [version.document_id, *[value for value in extras if value != version.document_id]]


def design_files(db, version):
    result = []
    for document_id in version_document_ids(version):
        document = db.query(BusinessDocument).filter_by(id=document_id).first()
        file = db.query(DocumentVersion).filter_by(
            document_id=document_id, version_number=document.current_version if document else 1
        ).first()
        if file:
            try:
                file = resolve_document_version(db, file)
                result.append((file, file.stored_name))
            except HTTPException:
                continue
    if not result:
        raise HTTPException(404, "Design file not found")
    return result


def design_file(db, version):
    return design_files(db, version)[0]


DELIVERABLE_ORDER = {
    "3d render": 0,
    "2d layout": 1,
    "floor plan": 2,
    "electrical drawing": 3,
}


def _deliverable_label(db, document):
    if document.related_module == "Design Task" and document.related_record_id:
        task = db.query(DesignTask).filter_by(id=document.related_record_id).first()
        if task:
            return task.title
    tags = [part.strip() for part in (document.tags or "").split(",") if part.strip()]
    return next((tag for tag in tags if tag.lower() not in {"design", "combined-client-review"}), document.name)


def _pdf_page_source(file, content):
    if file.extension == ".pdf":
        return PdfReader(BytesIO(content))
    if file.extension not in {".jpg", ".jpeg", ".png"}:
        raise HTTPException(422, f"{file.original_name} cannot be included in client review. Use PDF, JPG or PNG.")
    image = Image.open(BytesIO(content))
    if image.mode in {"RGBA", "LA", "P"}:
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, "white")
        background.paste(rgba, mask=rgba.getchannel("A"))
        image = background
    else:
        image = image.convert("RGB")
    buffer = BytesIO()
    image.save(buffer, format="PDF", resolution=150)
    buffer.seek(0)
    return PdfReader(buffer)


def ensure_client_review_package(db, row, version, user):
    """Create one ordered review PDF while retaining every source document."""
    documents = []
    existing_combined = None
    for document_id in version_document_ids(version):
        document = db.query(BusinessDocument).filter_by(id=document_id).first()
        if not document:
            continue
        if "combined-client-review" in (document.tags or ""):
            existing_combined = document
        else:
            current = db.query(DocumentVersion).filter_by(document_id=document.id, version_number=document.current_version).first()
            if current:
                try:
                    current = resolve_document_version(db, current)
                    documents.append((document, current, current.stored_name))
                except HTTPException:
                    continue
    if existing_combined:
        source_ids = [document.id for document, _, _ in documents]
        version.document_id = existing_combined.id
        version.extra_document_ids = json.dumps(source_ids)
        return design_file(db, version)
    if len(documents) < 2:
        return design_file(db, version)
    documents.sort(key=lambda item: (DELIVERABLE_ORDER.get(_deliverable_label(db, item[0]).strip().lower(), 10), item[0].created_at, item[0].id))
    writer = PdfWriter()
    for _, current, stored_name in documents:
        reader = _pdf_page_source(current, read_bytes("document_storage", stored_name))
        for page in reader.pages:
            writer.add_page(page)
    stored_name = f"{uuid4().hex}.pdf"
    output = BytesIO(); writer.write(output); payload = output.getvalue()
    write_bytes("document_storage", stored_name, payload, "application/pdf")
    original_name = f"{row.request_code}-V{version.version_number}-Client-Review.pdf"
    combined = BusinessDocument(
        name=f"{row.request_code} · V{version.version_number} · Combined Client Review",
        document_type="Booth Design", description="Ordered client-review package",
        tags="design,combined-client-review", related_module="Design Request",
        related_record_id=row.id, client_id=row.client_id, current_version=1, uploaded_by=user.id,
    )
    db.add(combined); db.flush(); combined.document_code = f"DOC-{combined.id:06d}"
    combined_file = DocumentVersion(
        document_id=combined.id, version_number=1, original_name=original_name,
        stored_name=stored_name, content_type="application/pdf", extension=".pdf",
        size_bytes=len(payload), uploaded_by=user.id,
    )
    db.add(combined_file)
    db.add(DocumentAuditLog(document_id=combined.id, actor_id=user.id, action="combined_for_client_review",
        details=json.dumps({"design_request":row.request_code, "design_version":version.version_number,
            "ordered_sources":[{"type":_deliverable_label(db, document), "file":current.original_name} for document, current, _ in documents]})))
    source_ids = [document.id for document, _, _ in documents]
    version.document_id = combined.id
    version.extra_document_ids = json.dumps(source_ids)
    db.flush()
    return combined_file, stored_name


def send_design_review_email(recipient, company_name, request_code, version_number, review_url, file, path=None, config=None):
    config = config or {"host":smtplib.provider_endpoint(),
        "sender":os.getenv("EMAIL_FROM_EMAIL") or os.getenv("SMTP_FROM_EMAIL"), "port":443,
        "username":"oauth2", "password":os.getenv("EMAIL_API_ACCESS_TOKEN"), "use_ssl":True, "use_tls":False}
    host = config["host"]
    sender = config["sender"]
    if not host or not sender:
        raise RuntimeError("Email is not configured. Ask an administrator to configure SMTP in Settings.")
    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = f"Here’s your design for review · {company_name}"
    message.set_content(
        f"Hello,\n\nHere’s your design for review ({request_code}, version {version_number}).\n\n"
        f"Open the secure review page to preview the design and approve it, request changes, or reject it:\n{review_url}\n\n"
        "The design file is attached for your reference. This secure review link expires in 7 days and can be submitted once."
    )
    attachments = file if isinstance(file, list) else [(file, path)]
    for attachment, stored_name in attachments:
        maintype, subtype = (attachment.content_type or "application/octet-stream").split("/", 1)
        message.add_attachment(read_bytes("document_storage", stored_name), maintype=maintype, subtype=subtype, filename=attachment.original_name)
    port = config["port"]
    username, password = config["username"], config["password"]
    use_ssl = config["use_ssl"]
    smtp_class = smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    with smtp_class(host, port, timeout=20) as smtp:
        if not use_ssl and config["use_tls"]:
            smtp.starttls()
        if username:
            smtp.login(username, password or "")
        smtp.send_message(message)


def get_review(db, raw_token, require_unused=True):
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest()
    token = db.query(DesignReviewToken).filter_by(token_hash=token_hash).first()
    if not token or token.expires_at < datetime.utcnow() or (require_unused and token.used_at):
        raise HTTPException(410, "This design review link is invalid, expired, or has already been used")
    row = db.query(DesignRequest).filter_by(id=token.design_request_id).first()
    version = db.query(DesignVersion).filter_by(id=token.design_version_id).first()
    if not row or not version:
        raise HTTPException(404, "Design review not found")
    return token, row, version


def review_page(raw_token, row, version, file, notice="", finalized=False):
    safe_company = html.escape(row.client.company_name or "Client")
    safe_request = html.escape(row.request_code or "Design")
    safe_filename = html.escape(file.original_name or f"Design version {version.version_number}")
    notice_html = f'<p class="notice">{notice}</p>' if notice else ""
    file_url = f"/api/design-review/{raw_token}/file"
    if (file.content_type or "").startswith("image/"):
        preview_html = f'<div class="preview"><img src="{file_url}" alt="{safe_filename}"></div>'
    elif file.content_type == "application/pdf":
        preview_html = f'<object class="preview" data="{file_url}" type="application/pdf"><p>Preview unavailable. <a href="{file_url}" target="_blank">Open the design PDF</a>.</p></object>'
    else:
        preview_html = f'<div class="unsupported"><p>This file type cannot be previewed in the browser.</p><a href="{file_url}" target="_blank">Open {safe_filename}</a></div>'
    actions_html = "" if finalized else f"""<form method="post" action="/api/design-review/{raw_token}/respond">
    <label for="comments"><strong>Comments or feedback</strong></label><textarea id="comments" name="comments" placeholder="Add comments for the Design Team (required when requesting changes or rejecting)"></textarea>
    <div class="actions"><button name="decision" value="Approved">Approve Design</button><button class="changes" name="decision" value="Changes Requested">Request Changes</button><button class="reject" name="decision" value="Rejected">Reject Design</button></div></form>"""
    return HTMLResponse(f"""<!doctype html><html><head><meta name="viewport" content="width=device-width"><title>Design review</title>
    <style>body{{margin:0;background:#f4f7fb;color:#17233a;font:16px Arial}}main{{max-width:900px;margin:35px auto;padding:25px;background:white;border-radius:14px;box-shadow:0 12px 35px #17233a16}}.preview{{box-sizing:border-box;display:block;width:100%;height:560px;object-fit:contain;background:#f8fafc;border:1px solid #dbe4ef;border-radius:10px}}.unsupported{{padding:45px;text-align:center;background:#f8fafc;border:1px solid #dbe4ef;border-radius:10px}}form{{margin-top:18px;padding:18px;border:1px solid #dbe4ef;border-radius:10px}}textarea{{box-sizing:border-box;width:100%;min-height:110px;margin:8px 0 14px;padding:11px;border:1px solid #cbd5e1;border-radius:8px}}.actions{{display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px}}button{{padding:12px;border:0;border-radius:8px;color:white;background:#15803d;font-weight:700;cursor:pointer}}button.changes{{background:#d97706}}button.reject{{background:#dc2626}}.notice{{padding:12px;background:#ecfdf3;color:#166534;border-radius:8px}}@media(max-width:700px){{main{{margin:0;padding:16px;border-radius:0}}.preview{{height:420px}}.actions{{grid-template-columns:1fr}}}}</style></head>
    <body><main><h1>{safe_company}</h1><p>{safe_request} · Design version {version.version_number} · {safe_filename}</p>{notice_html}
    {preview_html}{actions_html}</main></body></html>""")


def serialize_version(db, version):
    files = []
    for document_id in version_document_ids(version):
        document = db.query(BusinessDocument).filter_by(id=document_id).first()
        current = db.query(DocumentVersion).filter_by(document_id=document_id, version_number=document.current_version if document else 1).first()
        if current:
            files.append({"document_id":document_id,"filename":current.original_name,"content_type":current.content_type,
                "can_preview":current.extension in {".pdf", ".jpg", ".jpeg", ".png"}})
    current = files[0] if files else None
    return {"id":version.id, "version":version.version_number, "label":version.label, "status":version.status,
        "is_final":version.is_final, "is_locked":version.is_locked, "document_id":version.document_id,
        "filename":current["filename"] if current else None, "content_type":current["content_type"] if current else None,
        "can_preview":bool(current and current["can_preview"]), "files":files,
        "uploaded_by":version.uploader.name, "created_at":version.created_at}


def serialize_task_files(db, task):
    files = []
    documents = db.query(BusinessDocument).filter_by(
        related_module="Design Task", related_record_id=task.id, is_archived=False
    ).order_by(BusinessDocument.created_at).all()
    for document in documents:
        current = db.query(DocumentVersion).filter_by(
            document_id=document.id, version_number=document.current_version
        ).first()
        if current:
            files.append({"document_id":document.id, "filename":current.original_name,
                "content_type":current.content_type, "size_bytes":current.size_bytes,
                "can_preview":current.extension in {".pdf", ".jpg", ".jpeg", ".png"},
                "uploaded_by":current.uploader.name, "created_at":current.created_at})
    return files


def serialize(db, row, detail=False):
    booth, exhibition = row.booth, row.exhibition
    result = {"id":row.id, "request_id":row.request_code, "status":row.status, "current_stage":row.current_stage,
        "client_id":row.client_id, "company_name":row.client.company_name, "exhibition_id":row.exhibition_id,
        "lead_id":row.lead_id, "lead_code":row.lead.lead_code if row.lead else None, "client_type":row.client.client_type,
        "exhibition_name":exhibition.name if exhibition else None, "exhibition_start":exhibition.start_date if exhibition else None, "exhibition_end":exhibition.end_date if exhibition else None,
        "venue":exhibition.venue if exhibition else None, "hall_number":booth.hall_number if booth else None, "booth_id":row.booth_id,
        "booth_code":booth.booth_code if booth else None, "booth_number":booth.booth_number if booth else None, "width":float(booth.width) if booth else None, "length":float(booth.length) if booth else None,
        "area":float(booth.area) if booth else None, "booth_type":booth.category.name if booth and booth.category else None, "booking_id":row.booking_id,
        "sales_executive":row.sales_executive.name, "assigned_designer_id":row.assigned_designer_id,
        "assigned_designer":row.assigned_designer.name if row.assigned_designer else "Unassigned",
        "required_delivery_date":row.required_delivery_date, "budget":float(row.budget) if row.budget is not None else None,
        "created_at":row.created_at, "updated_at":row.updated_at}
    if detail:
        result["brief"] = {key:getattr(row,key) for key in BriefPayload.model_fields}
        brief_file = row.lead.brief_attachment if row.lead else None
        result["brief_file"] = ({"id":brief_file.id, "name":brief_file.original_name,
            "content_type":brief_file.content_type, "size_bytes":brief_file.size_bytes,
            "can_preview":brief_file.content_type in {"application/pdf", "image/jpeg", "image/png", "image/webp"},
            "created_at":brief_file.created_at} if brief_file else None)
        result["stages"] = [{"id":x.id,"stage":x.stage,"status":x.status,"responsible":x.responsible_user.name if x.responsible_user else "System","deadline":x.deadline,"notes":x.notes,"completed_at":x.completed_at,"created_at":x.created_at} for x in db.query(DesignStageHistory).filter_by(design_request_id=row.id).order_by(DesignStageHistory.id).all()]
        result["versions"] = [serialize_version(db,x) for x in db.query(DesignVersion).filter_by(design_request_id=row.id).order_by(DesignVersion.version_number.desc()).all()]
        result["feedback"] = [{"id":x.id,"version_id":x.design_version_id,"feedback":x.feedback,"type":x.feedback_type,"created_by":x.creator.name,"created_at":x.created_at} for x in db.query(DesignFeedback).filter_by(design_request_id=row.id).order_by(DesignFeedback.created_at.desc()).all()]
        tasks = db.query(DesignTask).filter_by(design_request_id=row.id).order_by(DesignTask.deadline).all()
        result["tasks"] = [{"id":x.id,"task_id":x.task_code,"title":x.title,"description":x.description,"assigned_to":x.assigned_to,"assignee":x.assignee.name,"deadline":x.deadline,"status":x.status,"completed_at":x.completed_at,"submitted_at":x.submitted_at,"reviewed_at":x.reviewed_at,"reviewed_by":x.reviewer.name if x.reviewer else None,"review_feedback":x.review_feedback,"files":serialize_task_files(db,x)} for x in tasks]
        completed_tasks = sum(x.status == "Completed" for x in tasks)
        result["task_progress"] = {"total":len(tasks),"completed":completed_tasks,"open":len(tasks)-completed_tasks,
            "percent":round(completed_tasks * 100 / len(tasks)) if tasks else 100}
    return result


@router.get("/options")
def options(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if role_name(user) not in {"Administrator","Sales Manager","Sales Executive","Design Team","Managing Director"}: raise HTTPException(403,"Design module access denied")
    designers = db.query(User).filter(User.is_active.is_(True), User.role.has(name="Design Team")).order_by(User.name).all()
    return {"stages":STAGES,"file_types":FILE_TYPES,"task_types":DESIGN_TASK_TYPES,"designers":[{"id":x.id,"name":x.name,"email":x.email} for x in designers]}


@router.get("/dashboard")
def dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    query = scoped_query(db,user); rows=query.all(); today=date.today()
    completed=[x for x in rows if x.approved_at]
    turnaround=[(x.approved_at-x.created_at).total_seconds()/86400 for x in completed]
    workload=db.query(User.name,func.count(DesignRequest.id)).join(DesignRequest,DesignRequest.assigned_designer_id==User.id).filter(User.role.has(name="Design Team"),DesignRequest.status!="Production").group_by(User.id).all()
    return {"total":len(rows),"new":sum(x.status=="New Request" for x in rows),"in_progress":sum(x.status in {"Brief Received","Assigned","Concept Design","Internal Review"} for x in rows),"awaiting_client_approval":sum(x.status=="Client Review" for x in rows),"revisions":sum(x.status=="Revision" for x in rows),"approved":len(completed),"overdue":sum(bool(x.required_delivery_date and x.required_delivery_date<today and not x.approved_at) for x in rows),"due_today":sum(x.required_delivery_date==today and not x.approved_at for x in rows),"designer_workload":[{"designer":name,"open_requests":count} for name,count in workload],"average_turnaround_days":round(sum(turnaround)/len(turnaround),1) if turnaround else None}


@router.get("")
def list_requests(status_filter:str|None=None, search:str|None=None, user:User=Depends(get_current_user), db:Session=Depends(get_db)):
    query=scoped_query(db,user)
    if status_filter: query=query.filter(DesignRequest.status==status_filter)
    if search:
        term=f"%{search.strip()}%";query=query.filter(or_(DesignRequest.request_code.ilike(term),Client.company_name.ilike(term)))
    return [serialize(db,x) for x in query.order_by(DesignRequest.updated_at.desc()).all()]


@router.post("/from-lead/{lead_id}", status_code=status.HTTP_201_CREATED)
def create_from_lead(lead_id: int, payload: DesignRequestCreate,
                     user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if role_name(user) not in {"Sales Executive", "Sales Manager", "Administrator"}:
        raise HTTPException(403, "Only Sales can create a design request")
    query = db.query(Lead).filter(Lead.id == lead_id, Lead.is_archived.is_(False))
    if role_name(user) == "Sales Executive":
        query = query.filter(Lead.assigned_to == user.id)
    lead = query.first()
    if not lead:
        raise HTTPException(404, "Lead not found")
    if lead.status != "Brief":
        raise HTTPException(409, "Complete the Brief stage before creating a design request")
    if not lead.brief_json or not lead.brief_attachment:
        raise HTTPException(409, "Complete the structured Brief so its PDF can be generated before creating a design request")
    try:
        brief = BriefPayload.model_validate_json(lead.brief_json)
    except ValueError as exc:
        raise HTTPException(409, "The saved Brief is incomplete; update it before creating a design request") from exc
    existing = db.query(DesignRequest).filter_by(lead_id=lead.id).first()
    if existing:
        return serialize(db, existing, True)
    client = db.query(Client).filter_by(converted_from_lead_id=lead.id).first()
    if not client:
        duplicate = db.query(Client).filter(func.lower(Client.email) == lead.email.lower()).first() if lead.email else None
        if duplicate:
            raise HTTPException(409, "A client with this lead email already exists")
        client = Client(client_code="PENDING", client_type="Design Client", workflow_stage="Design Request",
            company_name=lead.company_name, contact_person=lead.contact_person, email=lead.email,
            phone=lead.phone, industry=lead.industry, country=lead.country, city=lead.city,
            assigned_to=lead.assigned_to or user.id, converted_from_lead_id=lead.id, status="Active")
        db.add(client); db.flush(); client.client_code=f"CLIENT-{client.id:06d}"
    exhibition = db.query(Exhibition).filter_by(id=payload.exhibition_id).first() if payload.exhibition_id else None
    if payload.exhibition_id and not exhibition:
        raise HTTPException(404, "Exhibition not found")
    delivery_date = brief.required_delivery_date
    if delivery_date and delivery_date < business_today():
        raise HTTPException(422, "Required delivery date must be today or a future date")
    row = DesignRequest(client_id=client.id, lead_id=lead.id, exhibition_id=payload.exhibition_id,
        sales_executive_id=lead.assigned_to or user.id, status="New Request", current_stage="New Request",
        **brief.model_dump())
    db.add(row); db.flush(); row.request_code=f"DESIGN-{row.id:06d}"
    db.add(DesignStageHistory(design_request_id=row.id, stage="New Request", status="Completed",
        responsible_user_id=user.id, notes="Created from qualified design lead", completed_at=datetime.utcnow()))
    add_stage(db, row, "Brief Received", user, notes=f"Sales Brief and {lead.brief_attachment.original_name} received")
    lead.status="Design Request"
    db.add(LeadActivity(lead_id=lead.id, actor_id=user.id, activity_type="Design Request", description=f"Created {row.request_code}"))
    for designer in db.query(User).filter(User.is_active.is_(True), User.role.has(name="Design Team")).all():
        notify(db, designer.id, row, f"New design request: {client.company_name}", "The structured Sales Brief and its generated PDF are ready for preview and assignment.", f"design-lead-created:{row.id}:{designer.id}")
    db.commit(); db.refresh(row)
    return serialize(db,row,True)

@router.get("/{request_id}")
def detail(request_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)): return serialize(db,get_request(db,request_id,user),True)


@router.get("/{request_id}/brief-file")
def brief_file(request_id:int,download:bool=False,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user)
    attachment=row.lead.brief_attachment if row.lead else None
    if not attachment or not exists("lead_uploads",attachment.stored_name):
        raise HTTPException(404,"Brief file not found")
    return file_response("lead_uploads",attachment.stored_name,attachment.content_type,attachment.original_name,inline=not download)


@router.put("/{request_id}/brief")
def save_brief(request_id:int,payload:BriefPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);ensure_modify(row,user)
    if row.approved_at: raise HTTPException(409,"Approved design requests are locked")
    if row.exhibition and payload.required_delivery_date>row.exhibition.start_date: raise HTTPException(422,"Design delivery must be on or before the exhibition start date")
    for key,value in payload.model_dump().items(): setattr(row,key,value)
    if STAGES.index(row.current_stage)<STAGES.index("Brief Received"): add_stage(db,row,"Brief Received",user,notes="Structured design brief completed")
    record_audit(db,module="Design",action="Design brief updated",user=user,new_value={"request":row.request_code})
    db.commit();return serialize(db,row,True)


@router.post("/{request_id}/assign")
def assign(request_id:int,payload:AssignPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);ensure_modify(row,user)
    if STAGES.index(row.current_stage) < STAGES.index("Brief Received"): raise HTTPException(409,"Complete the structured design brief before assignment")
    designer=db.query(User).filter_by(id=payload.designer_id,is_active=True).first()
    if not designer or designer.role.name!="Design Team": raise HTTPException(422,"Select an active Design Team user")
    if role_name(user)=="Design Team" and designer.id!=user.id: raise HTTPException(403,"Design Team users can only assign a request to themselves")
    row.assigned_designer_id=designer.id;add_stage(db,row,"Assigned",designer,notes=f"Assigned by {user.name}",deadline=payload.deadline)
    context = f"booth {row.booth.booth_number}" if row.booth else "design client workflow"
    notify(db,designer.id,row,f"Design request assigned: {row.client.company_name}",f"You were assigned {row.request_code} for {context}.",f"design-assigned:{row.id}:{designer.id}")
    db.commit();return serialize(db,row,True)


async def store(upload):
    original=Path(upload.filename or "design-file").name;extension=Path(original).suffix.lower()
    if extension not in EXTENSIONS: raise HTTPException(422,"Allowed formats: PDF, DOCX, XLSX, JPG, PNG and ZIP")
    content=await upload.read(MAX_BYTES+1)
    if not content: raise HTTPException(422,"The uploaded file is empty")
    if len(content)>MAX_BYTES: raise HTTPException(413,"Design files cannot exceed 20 MB")
    valid = (extension==".pdf" and content.startswith(b"%PDF-")) or (extension in {".docx",".xlsx",".zip"} and content.startswith(b"PK")) or (extension in {".jpg",".jpeg"} and content.startswith(b"\xff\xd8\xff")) or (extension==".png" and content.startswith(b"\x89PNG\r\n\x1a\n"))
    if not valid: raise HTTPException(422,"File content does not match its extension")
    stored=f"{uuid4().hex}{extension}";write_bytes("document_storage",stored,content,MIME_TYPES[extension])
    return original,stored,MIME_TYPES[extension],extension,len(content)


@router.post("/{request_id}/versions",status_code=status.HTTP_201_CREATED)
async def upload_version(request_id:int,label:str=Form(...),file_type:str=Form(...),attachments:list[UploadFile]=File(...),user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);ensure_modify(row,user)
    if row.approved_at: raise HTTPException(409,"The final approved design is locked")
    if row.assigned_designer_id!=user.id and role_name(user)!="Administrator": raise HTTPException(403,"Only the assigned designer can upload design versions")
    if row.current_stage not in {"Assigned","Revision"}: raise HTTPException(409,"A version can be uploaded after assignment or when a revision is requested")
    if file_type not in FILE_TYPES: raise HTTPException(422,"Invalid design file type")
    if not attachments: raise HTTPException(422,"Select at least one design file")
    if len(attachments)>10: raise HTTPException(422,"A design version can contain up to 10 files")
    number=(db.query(func.max(DesignVersion.version_number)).filter_by(design_request_id=row.id).scalar() or 0)+1
    document_ids=[]
    for index, attachment in enumerate(attachments, start=1):
        original,stored,content_type,extension,size=await store(attachment)
        document=BusinessDocument(name=f"{row.request_code} · V{number} · {file_type} · {index}",document_type="Booth Design",description=label,tags=f"design,{file_type}",related_module="Design Request",related_record_id=row.id,client_id=row.client_id,current_version=1,uploaded_by=user.id)
        db.add(document);db.flush();document.document_code=f"DOC-{document.id:06d}";document_ids.append(document.id)
        db.add(DocumentVersion(document_id=document.id,version_number=1,original_name=original,stored_name=stored,content_type=content_type,extension=extension,size_bytes=size,uploaded_by=user.id))
        db.add(DocumentAuditLog(document_id=document.id,actor_id=user.id,action="uploaded_for_design",details=json.dumps({"design_request":row.request_code,"file_type":file_type,"design_version":number})))
    version=DesignVersion(design_request_id=row.id,version_number=number,label=label,document_id=document_ids[0],extra_document_ids=json.dumps(document_ids[1:]),status="Draft",uploaded_by=user.id);db.add(version)
    add_stage(db,row,"Concept Design" if number==1 else "Revision",user,notes=f"Version {number} uploaded with {len(document_ids)} file(s): {label}")
    db.commit();return serialize(db,row,True)


@router.get("/versions/{version_id}/file")
def version_file(version_id:int,download:bool=False,document_id:int|None=None,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    version=db.query(DesignVersion).filter_by(id=version_id).first()
    if not version: raise HTTPException(404,"Design version not found")
    get_request(db,version.design_request_id,user)
    selected_id=document_id or version.document_id
    if selected_id not in version_document_ids(version): raise HTTPException(404,"Design file not found in this version")
    document=db.query(BusinessDocument).filter_by(id=selected_id).first()
    file=db.query(DocumentVersion).filter_by(document_id=selected_id,version_number=document.current_version if document else 1).first()
    file=resolve_document_version(db,file);db.commit()
    return file_response("document_storage",file.stored_name,file.content_type,file.original_name,inline=not download)


@router.delete("/versions/{version_id}")
def delete_version(version_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    version=db.query(DesignVersion).filter_by(id=version_id).first()
    if not version: raise HTTPException(404,"Design version not found")
    row=get_request(db,version.design_request_id,user);ensure_modify(row,user)
    if row.assigned_designer_id!=user.id and role_name(user)!="Administrator":
        raise HTTPException(403,"Only the assigned designer can delete a design version")
    if version.is_final or version.is_locked or row.final_version_id==version.id or row.approved_at:
        raise HTTPException(409,"The final approved design is locked and cannot be deleted")
    if version.status=="Client Reviewing" or row.current_stage=="Client Review":
        raise HTTPException(409,"A design currently with the client cannot be deleted. Wait for the client's response")
    documents=[]; stored_files=[]
    for document_id in version_document_ids(version):
        document=db.query(BusinessDocument).filter_by(id=document_id).first()
        if not document: continue
        file=db.query(DocumentVersion).filter_by(document_id=document.id,version_number=document.current_version).first()
        documents.append(document);stored_files.append(file)
    db.query(DesignReviewToken).filter_by(design_version_id=version.id).delete(synchronize_session=False)
    db.query(DesignFeedback).filter_by(design_version_id=version.id).delete(synchronize_session=False)
    for document in documents:
        db.query(DocumentAuditLog).filter_by(document_id=document.id).delete(synchronize_session=False)
        db.query(DocumentVersion).filter_by(document_id=document.id).delete(synchronize_session=False)
    db.delete(version);db.flush()
    for document in documents: db.delete(document)
    remaining=db.query(DesignVersion).filter_by(design_request_id=row.id).count()
    row.current_stage="Revision" if remaining else "Assigned";row.status=row.current_stage
    db.add(DesignStageHistory(design_request_id=row.id,stage=row.current_stage,status="Pending",responsible_user_id=user.id,notes=f"Design version {version.version_number} deleted"))
    record_audit(db,module="Design",action="Design version deleted",user=user,old_value={"request":row.request_code,"version":version.version_number,"files":[file.original_name for file in stored_files if file]})
    db.commit()
    for file in stored_files:
        if file: delete_file("document_storage",file.stored_name)
    return serialize(db,row,True)


@router.post("/{request_id}/internal-review")
def internal_review(request_id:int,payload:FeedbackPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);ensure_modify(row,user)
    if row.assigned_designer_id!=user.id and role_name(user)!="Administrator": raise HTTPException(403,"Only the assigned designer can complete internal review")
    if row.current_stage not in {"Concept Design","Revision"}: raise HTTPException(409,"Internal review follows a newly uploaded concept or revision")
    open_tasks=db.query(DesignTask).filter(DesignTask.design_request_id==row.id,DesignTask.status!="Completed").all()
    if open_tasks:
        names=", ".join(task.title for task in open_tasks[:4])
        suffix="…" if len(open_tasks)>4 else ""
        raise HTTPException(409,f"Complete all design tasks before Internal Review. Open: {names}{suffix}")
    tasks=db.query(DesignTask).filter_by(design_request_id=row.id).all()
    task_documents=[]
    for task in tasks:
        documents=db.query(BusinessDocument).filter_by(related_module="Design Task",related_record_id=task.id,is_archived=False).all()
        if not documents: raise HTTPException(409,f"{task.title} has no uploaded deliverable")
        task_documents.extend(documents)
    version=db.query(DesignVersion).filter_by(design_request_id=row.id).order_by(DesignVersion.version_number.desc()).first()
    if tasks:
        document_ids=[document.id for document in task_documents]
        existing_ids=version_document_ids(version) if version else []
        if set(existing_ids)!=set(document_ids):
            number=(version.version_number+1) if version else 1
            version=DesignVersion(design_request_id=row.id,version_number=number,
                label=f"V{number} - Combined task deliverables",
                document_id=document_ids[0],extra_document_ids=json.dumps(document_ids[1:]),
                status="Draft",uploaded_by=user.id)
            db.add(version);db.flush()
    if not version: raise HTTPException(409,"Upload a concept before internal review")
    if len(version_document_ids(version)) > 1:
        ensure_client_review_package(db,row,version,user)
    version.status="Internally Reviewed";add_stage(db,row,"Internal Review",user,notes=payload.feedback)
    db.commit();return serialize(db,row,True)


@router.post("/{request_id}/send-client")
def send_client(request_id:int,background_tasks:BackgroundTasks,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);ensure_modify(row,user)
    if row.assigned_designer_id!=user.id and role_name(user)!="Administrator": raise HTTPException(403,"Only the assigned designer can submit a design for client review")
    if row.current_stage!="Internal Review": raise HTTPException(409,"Complete internal review before client review")
    version=db.query(DesignVersion).filter_by(design_request_id=row.id).order_by(DesignVersion.version_number.desc()).first()
    if not version or version.status!="Internally Reviewed": raise HTTPException(409,"Complete internal review before sending the design to the client")
    if not row.client.email: raise HTTPException(422,"Add the client's email address before sending the design for review")
    review_file=ensure_client_review_package(db,row,version,user)
    email_config=smtp_settings(db)
    if not email_config["host"] or not email_config["sender"]:
        raise HTTPException(502,"Design email delivery failed: Email is not configured. Ask an administrator to configure SMTP in Settings.")
    raw_token=secrets.token_urlsafe(32)
    token=DesignReviewToken(design_request_id=row.id,design_version_id=version.id,
        token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),recipient=row.client.email,
        expires_at=datetime.utcnow()+timedelta(days=7))
    db.add(token)
    try:
        review_url=external_action_url(f"api/design-review/{raw_token}")
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc
    version.status="Client Reviewing";add_stage(db,row,"Client Review",user,notes=f"Version {version.version_number} sent for client review")
    row.client.workflow_stage="Client Review"
    if row.lead:
        row.lead.status="Design Request"
        db.add(LeadActivity(lead_id=row.lead.id,actor_id=user.id,activity_type="Client Review",description=f"Design V{version.version_number} sent to the client for review"))
    notify(db,row.sales_executive_id,row,f"Design sent for review: {row.client.company_name}",f"Design V{version.version_number} was emailed to {row.client.email}.",f"design-client-review:{version.id}")
    recipient,company,request_code,version_number=row.client.email,row.client.company_name,row.request_code,version.version_number
    db.commit()
    background_tasks.add_task(send_design_review_email,recipient,company,request_code,version_number,review_url,review_file[0],review_file[1],email_config)
    result=serialize(db,row,True);result["message"]=f"Design review email queued for {recipient}";return result


@router.post("/{request_id}/feedback")
def feedback(request_id:int,payload:FeedbackPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    get_request(db,request_id,user)
    raise HTTPException(410,"Client feedback is accepted only through the secure email review link")


@router.post("/{request_id}/approve")
def approve(request_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    get_request(db,request_id,user)
    raise HTTPException(410,"Client approval is accepted only through the secure email review link")


@public_router.get("/{raw_token}")
def public_review(raw_token:str,db:Session=Depends(get_db)):
    _,row,version=get_review(db,raw_token)
    file,_=design_file(db,version)
    return review_page(raw_token,row,version,file)


@public_router.get("/{raw_token}/file")
def public_review_file(raw_token:str,db:Session=Depends(get_db)):
    _,_,version=get_review(db,raw_token,require_unused=False)
    file,stored_name=design_file(db,version)
    return file_response("document_storage",stored_name,file.content_type,file.original_name,True,{"Cache-Control":"private, no-store"})


def complete_public_review(db,raw_token,decision,comments=None):
    token,row,version=get_review(db,raw_token)
    if version.status!="Client Reviewing" or row.current_stage!="Client Review":
        raise HTTPException(409,"This design is no longer awaiting client review")
    actor=row.sales_executive
    token.used_at=datetime.utcnow();token.decision=decision
    comments=(comments or "").strip()
    if decision in {"Changes Requested","Rejected"} and len(comments)<2:
        raise HTTPException(422,"Comments are required when requesting changes or rejecting a design")
    if decision=="Approved":
        for old in db.query(DesignVersion).filter_by(design_request_id=row.id).all(): old.is_final=False
        version.status="Approved";version.is_final=True;version.is_locked=True
        row.final_version_id=version.id;row.approved_at=datetime.utcnow();row.client.workflow_stage="Design Approved"
        if row.lead:
            row.lead.status="Converted"
            db.add(LeadActivity(lead_id=row.lead.id,actor_id=actor.id,activity_type="Design Approved",description=f"Client approved design {row.request_code}"))
            db.add(LeadActivity(lead_id=row.lead.id,actor_id=actor.id,activity_type="Conversion",description="Approved Design Lead converted to Design Client"))
        if comments:
            db.add(DesignFeedback(design_request_id=row.id,design_version_id=version.id,feedback=comments,feedback_type="Approval Comment",created_by=actor.id))
        add_stage(db,row,"Client Approval",actor,notes=comments or f"Client approved version {version.version_number}; locked as FINAL")
        row.status="Completed";row.completed_at=datetime.utcnow()
        notify(db,row.sales_executive_id,row,f"Design approved: {row.client.company_name}","The client approved the design. You can now create the quotation.",f"design-client-approved:{version.id}")
    elif decision=="Changes Requested":
        db.add(DesignFeedback(design_request_id=row.id,design_version_id=version.id,feedback=comments,feedback_type="Changes Requested",created_by=actor.id))
        version.status="Changes Requested";row.client.workflow_stage="Design Revision"
        add_stage(db,row,"Revision",actor,notes=comments)
        notify(db,row.assigned_designer_id,row,f"Changes requested: {row.client.company_name}",comments,f"design-client-changes:{version.id}")
    else:
        version.status="Rejected";row.status="Rejected";row.client.workflow_stage="Lost";row.client.status="Inactive"
        db.add(DesignFeedback(design_request_id=row.id,design_version_id=version.id,feedback=comments,feedback_type="Rejected",created_by=actor.id))
        if row.lead:
            row.lead.status="Lost"
            db.add(LeadActivity(lead_id=row.lead.id,actor_id=actor.id,activity_type="Lost",description=f"Client rejected design {row.request_code}: {comments}"))
        db.add(DesignStageHistory(design_request_id=row.id,stage="Client Review",status="Rejected",responsible_user_id=actor.id,notes=comments,completed_at=datetime.utcnow()))
        notify(db,row.sales_executive_id,row,f"Design rejected: {row.client.company_name}",comments,f"design-client-rejected:{version.id}")
    db.commit()
    file,_=design_file(db,version)
    return review_page(raw_token,row,version,file,f"Your response has been recorded: {decision}.",finalized=True)


@public_router.post("/{raw_token}/respond")
def public_respond(raw_token:str,decision:str=Form(...),comments:str=Form(default=""),db:Session=Depends(get_db)):
    if decision not in {"Approved","Changes Requested","Rejected"}:
        raise HTTPException(422,"Select Approve Design, Request Changes, or Reject Design")
    return complete_public_review(db,raw_token,decision,comments)


@public_router.post("/{raw_token}/approve")
def public_approve(raw_token:str,db:Session=Depends(get_db)):
    return complete_public_review(db,raw_token,"Approved")


@public_router.post("/{raw_token}/request-changes")
def public_changes(raw_token:str,comments:str=Form(...),db:Session=Depends(get_db)):
    return complete_public_review(db,raw_token,"Changes Requested",comments.strip())


@public_router.post("/{raw_token}/reject")
def public_reject(raw_token:str,comments:str=Form(...),db:Session=Depends(get_db)):
    return complete_public_review(db,raw_token,"Rejected",comments.strip())


@router.post("/{request_id}/tasks",status_code=status.HTTP_201_CREATED)
def create_task(request_id:int,payload:TaskPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user)
    if row.assigned_designer_id!=user.id and role_name(user)!="Administrator":
        raise HTTPException(403,"Only the primary designer can create and assign design tasks")
    if row.current_stage not in {"Assigned","Concept Design","Revision"}:
        raise HTTPException(409,"Design tasks can only be created before Internal Review")
    assignee=db.query(User).filter_by(id=payload.assigned_to,is_active=True).first()
    if not assignee or assignee.role.name!="Design Team": raise HTTPException(422,"Design tasks can only be assigned to active Design Team users")
    task=DesignTask(design_request_id=row.id,title=payload.title,description=payload.description,assigned_to=assignee.id,deadline=payload.deadline,status="Pending",created_by=user.id);db.add(task);db.flush();task.task_code=f"DTASK-{task.id:06d}"
    notify(db,assignee.id,row,f"Design task assigned: {payload.title}",f"{row.client.company_name} · due {payload.deadline.strftime('%d %b %Y %I:%M %p')}.",f"design-task:{task.id}")
    db.commit();return serialize(db,row,True)


@router.put("/{request_id}/tasks/{task_id}")
def task_status(request_id:int,task_id:int,payload:TaskStatusPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);task=db.query(DesignTask).filter_by(id=task_id,design_request_id=row.id).first()
    if not task: raise HTTPException(404,"Design task not found")
    if task.assigned_to!=user.id and role_name(user)!="Administrator": raise HTTPException(403,"Only the assigned designer can update this task")
    if row.current_stage not in {"Assigned","Concept Design","Revision"}:
        raise HTTPException(409,"Design tasks are locked after Internal Review")
    if payload.status=="Submitted" and not db.query(BusinessDocument).filter_by(
        related_module="Design Task",related_record_id=task.id,is_archived=False).first():
        raise HTTPException(409,"Upload at least one task deliverable before submitting this task for review")
    if task.status == "Completed":
        raise HTTPException(409,"An accepted task is locked")
    if task.status == "Submitted":
        raise HTTPException(409,"This task is awaiting review by the primary designer")
    if payload.status == "Pending" and task.status != "Pending":
        raise HTTPException(409,"A started task cannot be moved back to Pending")
    task.status=payload.status
    task.submitted_at=datetime.utcnow() if payload.status=="Submitted" else task.submitted_at
    task.completed_at=None
    if row.assigned_designer_id and row.assigned_designer_id != user.id:
        notify(db,row.assigned_designer_id,row,f"Design task {payload.status.lower()}: {task.title}",
            f"{task.assignee.name} marked {task.task_code} as {payload.status} for {row.client.company_name}.",
            f"design-task-status:{task.id}:{payload.status}")
    db.commit();return serialize(db,row,True)


@router.post("/{request_id}/tasks/{task_id}/review")
def review_task(request_id:int,task_id:int,payload:TaskReviewPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user)
    task=db.query(DesignTask).filter_by(id=task_id,design_request_id=row.id).first()
    if not task: raise HTTPException(404,"Design task not found")
    if row.assigned_designer_id!=user.id and role_name(user)!="Administrator":
        raise HTTPException(403,"Only the primary designer can review submitted design tasks")
    if task.status!="Submitted": raise HTTPException(409,"The assigned designer must submit this task before review")
    feedback=(payload.feedback or "").strip()
    if payload.decision=="Request Changes" and len(feedback)<2:
        raise HTTPException(422,"Feedback is required when requesting changes")
    now=datetime.utcnow();task.reviewed_at=now;task.reviewed_by=user.id;task.review_feedback=feedback or "Accepted by primary designer"
    if payload.decision=="Accept":
        task.status="Completed";task.completed_at=now
        title=f"Design task accepted: {task.title}"
        body=f"{user.name} accepted {task.task_code} for {row.client.company_name}."
    else:
        task.status="Changes Requested";task.completed_at=None
        title=f"Changes requested: {task.title}"
        body=f"{user.name} requested changes to {task.task_code} for {row.client.company_name}. Feedback: {feedback}"
    notify(db,task.assigned_to,row,title,body,f"design-task-review:{task.id}:{now.timestamp()}")
    record_audit(db,module="Design",action=f"Design task {payload.decision.lower()}",user=user,
        old_value={"task":task.task_code,"status":"Submitted"},new_value={"status":task.status,"feedback":task.review_feedback})
    db.commit();return serialize(db,row,True)


def get_task_file_access(db, task_id, document_id, user):
    task=db.query(DesignTask).filter_by(id=task_id).first()
    if not task: raise HTTPException(404,"Design task not found")
    row=db.query(DesignRequest).filter_by(id=task.design_request_id).first()
    assigned_to_request = db.query(DesignTask).filter_by(design_request_id=row.id,assigned_to=user.id).first()
    allowed={task.assigned_to,row.assigned_designer_id}
    if user.id not in allowed and not assigned_to_request and role_name(user) not in {"Administrator","Sales Manager","Managing Director"}:
        raise HTTPException(403,"This task file is only available to designers working on this Design Request")
    document=db.query(BusinessDocument).filter_by(id=document_id,related_module="Design Task",related_record_id=task.id,is_archived=False).first()
    if not document: raise HTTPException(404,"Task file not found")
    current=db.query(DocumentVersion).filter_by(document_id=document.id,version_number=document.current_version).first()
    if not current: raise HTTPException(404,"Task file version not found")
    return task,row,document,current


@router.post("/{request_id}/tasks/{task_id}/files")
async def upload_task_files(request_id:int,task_id:int,attachments:list[UploadFile]=File(...),user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);task=db.query(DesignTask).filter_by(id=task_id,design_request_id=row.id).first()
    if not task: raise HTTPException(404,"Design task not found")
    if task.assigned_to!=user.id and role_name(user)!="Administrator": raise HTTPException(403,"Only the assigned designer can upload task deliverables")
    if row.current_stage not in {"Assigned","Concept Design","Revision"}: raise HTTPException(409,"Task files are locked after Internal Review")
    if task.status in {"Submitted","Completed"}: raise HTTPException(409,"Task files are locked while awaiting review or after acceptance")
    if not attachments or len(attachments)>10: raise HTTPException(422,"Select between 1 and 10 task files")
    for upload in attachments:
        original,stored,content_type,extension,size=await store(upload)
        document=BusinessDocument(name=f"{task.task_code} · {task.title}",document_type="Booth Design",
            description=f"Deliverable for {row.request_code}: {task.title}",tags=f"design-task,{task.task_code}",
            related_module="Design Task",related_record_id=task.id,client_id=row.client_id,uploaded_by=user.id)
        db.add(document);db.flush();document.document_code=f"DOC-{document.id:06d}"
        db.add(DocumentVersion(document_id=document.id,version_number=1,original_name=original,stored_name=stored,
            content_type=content_type,extension=extension,size_bytes=size,uploaded_by=user.id))
        db.add(DocumentAuditLog(document_id=document.id,actor_id=user.id,action="uploaded_for_design_task",
            details=json.dumps({"design_request":row.request_code,"task":task.task_code})))
    if row.current_stage=="Assigned": add_stage(db,row,"Concept Design",user,notes=f"Work started on {task.task_code}")
    task.status="In Progress";task.completed_at=None;task.submitted_at=None
    if row.assigned_designer_id and row.assigned_designer_id!=user.id:
        notify(db,row.assigned_designer_id,row,f"Task files uploaded: {task.title}",f"{task.assignee.name} uploaded {len(attachments)} file(s) for {row.client.company_name}.",f"design-task-files:{task.id}:{datetime.utcnow().timestamp()}")
    db.commit();return serialize(db,row,True)


@router.get("/tasks/{task_id}/files/{document_id}")
def task_file(task_id:int,document_id:int,download:bool=False,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    _,_,_,current=get_task_file_access(db,task_id,document_id,user)
    current=resolve_document_version(db,current);db.commit()
    return file_response("document_storage",current.stored_name,current.content_type,current.original_name,inline=not download)


@router.delete("/{request_id}/tasks/{task_id}/files/{document_id}")
def delete_task_file(request_id:int,task_id:int,document_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);task,_,document,current=get_task_file_access(db,task_id,document_id,user)
    if task.design_request_id!=row.id: raise HTTPException(404,"Task file not found")
    if task.assigned_to!=user.id and role_name(user)!="Administrator": raise HTTPException(403,"Only the assigned designer can remove a task deliverable")
    if row.current_stage not in {"Assigned","Concept Design","Revision"}: raise HTTPException(409,"Task files are locked after Internal Review")
    if task.status in {"Submitted","Completed"}: raise HTTPException(409,"Task files are locked while awaiting review or after acceptance")
    db.query(DocumentAuditLog).filter_by(document_id=document.id).delete(synchronize_session=False)
    db.query(DocumentVersion).filter_by(document_id=document.id).delete(synchronize_session=False);db.delete(document)
    task.status="In Progress";task.completed_at=None;db.commit()
    delete_file("document_storage",current.stored_name)
    return serialize(db,row,True)
