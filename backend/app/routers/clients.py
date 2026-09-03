import json
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import or_
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from sqlalchemy import func

from app.database import get_db
from app.dependencies import require_role
from app.document_service import register_external_document
from app.models import (BusinessDocument, Client, ClientAttachment, ClientCommunication, ClientContact,
                        ClientExhibition, ClientQuotation, DesignRequest, DesignVersion, DocumentVersion,
                        Exhibition, Invoice, User)
from app.config import data_path
from app.storage import delete as delete_file, exists, file_response, write_bytes

router = APIRouter(prefix="/api/clients", tags=["Client Management"])
CLIENT_UPLOADS = data_path("client_uploads")
STORAGE_NAMESPACE = "client_uploads"
ALLOWED = {"application/pdf", "image/jpeg", "image/png", "image/webp",
           "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}


class ClientUpdate(BaseModel):
    company_name: str | None = Field(default=None, min_length=1)
    company_logo: str | None = None
    gst_vat_number: str | None = None
    website: str | None = None
    industry: str | None = None
    address: str | None = None
    country: str | None = None
    state: str | None = None
    city: str | None = None
    pin_code: str | None = None
    billing_address: str | None = None
    shipping_address: str | None = None
    contact_person: str | None = None
    secondary_contact: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    landline: str | None = None
    account_manager: str | None = None
    status: str = "Active"
    assigned_to: int | None = None
    status: str | None = None
    primary_contact: str | None = None
    mobile: str | None = None


class ClientCreate(BaseModel):
    company_name: str = Field(min_length=1)
    contact_person: str = Field(min_length=1)
    email: EmailStr
    phone: str = Field(min_length=10)
    gst_vat_number: str | None = None
    website: str | None = None
    industry: str | None = None
    address: str | None = None
    country: str | None = None
    state: str | None = None
    city: str | None = None
    pin_code: str | None = None
    billing_address: str | None = None
    shipping_address: str | None = None
    secondary_contact: str | None = None
    landline: str | None = None
    account_manager: str | None = None
    assigned_to: int | None = None
    status: str = "Active"


class ContactCreate(BaseModel):
    name: str = Field(min_length=1)
    designation: str | None = None
    email: EmailStr | None = None
    mobile: str | None = None
    is_primary: bool = False


class CommunicationCreate(BaseModel):
    communication_type: str = Field(min_length=1)
    summary: str = Field(min_length=1)


class ExhibitionLink(BaseModel):
    exhibition_id: int
    notes: str | None = None


def scoped_query(db: Session, user: User):
    query = db.query(Client)
    if user.role.name == "Sales Executive":
        query = query.filter(Client.assigned_to == user.id)
    return query


def get_owned(db: Session, client_id: int, user: User):
    client = scoped_query(db, user).filter(Client.id == client_id).first()
    if not client:
        raise HTTPException(status_code=404, detail="Client not found")
    return client


def serialize(client: Client):
    return {
        "id": client.id, "client_id": client.client_code or f"CLIENT-{client.id:06d}",
        "company_name": client.company_name,
        "client_type": client.client_type or "Design Client",
        "workflow_stage": client.workflow_stage or "Active",
        "company_logo": f"/client-files/{client.company_logo}" if client.company_logo else None,
        "gst_vat_number": client.gst_vat_number, "website": client.website,
        "industry": client.industry, "address": client.address, "country": client.country,
        "state": client.state, "city": client.city, "pin_code": client.pin_code,
        "billing_address": client.billing_address, "shipping_address": client.shipping_address,
        "primary_contact": client.contact_person, "secondary_contact": client.secondary_contact,
        "email": client.email, "mobile": client.phone, "landline": client.landline,
        "account_manager": client.account_manager_name,
        "account_manager_id": client.assigned_to, "status": client.status,
        "is_repeat_customer": client.is_repeat_customer, "is_archived": client.is_archived,
        "converted_from_lead_id": client.converted_from_lead_id, "created_at": client.created_at,
    }


@router.get("")
def list_clients(search: str | None = None, archived: bool = False, client_type: str | None = None,
                 user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    query = scoped_query(db, user)
    if client_type:
        if client_type not in {"Design Client", "Booth Client"}:
            raise HTTPException(status_code=422, detail="Client type must be Design Client or Booth Client")
        query = query.filter(Client.client_type == client_type)
    if archived:
        query = query.filter(Client.is_archived.is_(True))
    elif not search:
        query = query.filter(Client.is_archived.is_(False))
    if search:
        value = f"%{search.strip()}%"
        query = query.filter(or_(Client.client_code.ilike(value), Client.company_name.ilike(value), Client.email.ilike(value), Client.phone.ilike(value)))
    return [serialize(item) for item in query.order_by(Client.created_at.desc()).all()]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_client(payload: ClientCreate,
                  user: User = Depends(require_role(["Sales Executive", "Sales Manager"])),
                  db: Session = Depends(get_db)):
    email = str(payload.email).strip().lower()
    if db.query(Client).filter(func.lower(Client.email) == email).first():
        raise HTTPException(status_code=409, detail="A client with this email address already exists")
    assigned_to = user.id if user.role.name == "Sales Executive" else payload.assigned_to
    if payload.status not in {"Active", "Inactive"}:
        raise HTTPException(status_code=422, detail="Status must be Active or Inactive")
    if user.role.name == "Sales Manager" and assigned_to:
        executive = db.query(User).filter(User.id == assigned_to, User.role.has(name="Sales Executive")).first()
        if not executive:
            raise HTTPException(status_code=422, detail="Assigned account manager must be a Sales Executive")
    row = Client(
        client_code="PENDING", client_type="Booth Client", workflow_stage="Booth Client Created",
        company_name=payload.company_name.strip(), contact_person=payload.contact_person.strip(),
        email=email, phone=payload.phone.strip(), industry=payload.industry,
        gst_vat_number=payload.gst_vat_number, website=payload.website, address=payload.address,
        country=payload.country, state=payload.state, city=payload.city, pin_code=payload.pin_code,
        billing_address=payload.billing_address, shipping_address=payload.shipping_address,
        secondary_contact=payload.secondary_contact, landline=payload.landline,
        status=payload.status,
        assigned_to=assigned_to, account_manager_name=payload.account_manager or (user.name if user.role.name == "Sales Executive" else None),
    )
    db.add(row); db.flush(); row.client_code = f"CLIENT-{row.id:06d}"
    db.add(ClientCommunication(client_id=row.id, actor_id=user.id, communication_type="Client Creation", summary="Booth Client created"))
    db.commit(); db.refresh(row)
    return serialize(row)


@router.get("/options/sales-executives")
def sales_executive_options(user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    return [{"id": item.id, "name": item.name} for item in db.query(User).filter(User.role.has(name="Sales Executive"), User.is_active.is_(True)).order_by(User.name).all()]


@router.get("/options/exhibitions")
def exhibition_options(user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    return [{"id": item.id, "name": item.name} for item in db.query(Exhibition).order_by(Exhibition.start_date.desc()).all()]


@router.get("/{client_id}")
def client_detail(client_id: int, user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    client = get_owned(db, client_id, user)
    result = serialize(client)
    result["contacts"] = [{"id": c.id, "name": c.name, "designation": c.designation, "email": c.email, "mobile": c.mobile, "is_primary": c.is_primary} for c in db.query(ClientContact).filter_by(client_id=client.id).all()]
    result["communications"] = [{"id": c.id, "type": c.communication_type, "summary": c.summary, "actor": c.actor.name, "created_at": c.created_at} for c in db.query(ClientCommunication).filter_by(client_id=client.id).order_by(ClientCommunication.created_at.desc()).all()]
    result["attachments"] = [{"id": a.id, "name": a.original_name, "category": a.category, "content_type": a.content_type, "size_bytes": a.size_bytes, "created_at": a.created_at} for a in db.query(ClientAttachment).filter_by(client_id=client.id).order_by(ClientAttachment.created_at.desc()).all()]
    result["exhibitions"] = [{"id": link.id, "exhibition_id": exhibition.id, "name": exhibition.name, "notes": link.notes} for link, exhibition in db.query(ClientExhibition, Exhibition).join(Exhibition, Exhibition.id == ClientExhibition.exhibition_id).filter(ClientExhibition.client_id == client.id).all()]
    result["quotations"] = [{"id": q.id, "number": q.quotation_number, "amount": float(q.amount), "status": q.status, "issued_at": q.issued_at} for q in db.query(ClientQuotation).filter_by(client_id=client.id).order_by(ClientQuotation.issued_at.desc()).all()]
    result["payments"] = [{"id": i.id, "invoice_number": i.invoice_number, "amount": float(i.amount), "paid_amount": float(i.paid_amount), "status": i.status, "issued_at": i.issued_at} for i in db.query(Invoice).filter_by(client_id=client.id).order_by(Invoice.issued_at.desc()).all()]
    result["approved_design"] = None
    if client.client_type == "Design Client":
        request = db.query(DesignRequest).filter(
            DesignRequest.client_id == client.id, DesignRequest.final_version_id.isnot(None),
            DesignRequest.approved_at.isnot(None),
        ).order_by(DesignRequest.approved_at.desc()).first()
        version = db.query(DesignVersion).filter_by(id=request.final_version_id).first() if request else None
        if request and version:
            try:
                extra_ids = [int(value) for value in json.loads(version.extra_document_ids or "[]")]
            except (TypeError, ValueError, json.JSONDecodeError):
                extra_ids = []
            document_ids = [version.document_id, *[value for value in extra_ids if value != version.document_id]]
            files = []
            for document_id in document_ids:
                document = db.query(BusinessDocument).filter_by(id=document_id).first()
                current = db.query(DocumentVersion).filter_by(document_id=document_id, version_number=document.current_version if document else 1).first()
                if current:
                    files.append({"document_id": document_id, "filename": current.original_name,
                                  "content_type": current.content_type,
                                  "can_preview": current.extension in {".pdf", ".jpg", ".jpeg", ".png"}})
            result["approved_design"] = {"design_no": request.request_code, "version_id": version.id,
                                         "version": version.version_number, "approved_at": request.approved_at,
                                         "files": files}
    return result


@router.patch("/{client_id}")
@router.put("/{client_id}", include_in_schema=False)
def update_client(client_id: int, payload: ClientUpdate, user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    client = get_owned(db, client_id, user)
    changes = payload.model_dump(exclude_unset=True)
    if "primary_contact" in changes:
        changes["contact_person"] = changes.pop("primary_contact")
    if "mobile" in changes:
        changes["phone"] = changes.pop("mobile")
    if "account_manager" in changes:
        changes["account_manager_name"] = changes.pop("account_manager")
    if changes.get("status") not in (None, "Active", "Inactive"):
        raise HTTPException(status_code=422, detail="Status must be Active or Inactive")
    if "assigned_to" in changes and user.role.name != "Sales Manager":
        changes.pop("assigned_to")
    if changes.get("email"):
        duplicate = db.query(Client).filter(Client.id != client.id, func.lower(Client.email) == str(changes["email"]).strip().lower()).first()
        if duplicate:
            raise HTTPException(status_code=409, detail=f"Email address is already used by client {duplicate.client_code or duplicate.company_name}")
    for key, value in changes.items():
        setattr(client, key, str(value).lower() if key == "email" and value else value)
    db.add(ClientCommunication(client_id=client.id, actor_id=user.id, communication_type="Profile Update", summary="Client profile updated"))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Client email addresses must be unique")
    db.refresh(client)
    return serialize(client)


@router.post("/{client_id}/logo", status_code=status.HTTP_201_CREATED)
async def upload_company_logo(client_id: int, logo: UploadFile = File(...), user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    client = get_owned(db, client_id, user)
    if logo.content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(status_code=415, detail="Company logo must be a JPG, PNG, or WebP image")
    content = await logo.read()
    if not content or len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Company logo must be between 1 byte and 5 MB")
    suffix = Path(logo.filename or "logo").suffix.lower()
    stored = f"logo-{client.id}-{uuid.uuid4().hex}{suffix}"
    write_bytes(STORAGE_NAMESPACE, stored, content, logo.content_type)
    previous = client.company_logo
    client.company_logo = stored
    db.add(ClientCommunication(client_id=client.id, actor_id=user.id, communication_type="Profile Update", summary="Company logo updated"))
    db.commit()
    if previous and previous.startswith(f"logo-{client.id}-"):
        try:
            delete_file(STORAGE_NAMESPACE, previous)
        except HTTPException:
            # Preserve the successful replacement if cleanup of the old B2
            # object is temporarily unavailable.
            pass
    return {"company_logo": f"/api/clients/{client.id}/logo"}


@router.get("/{client_id}/logo")
def get_company_logo(client_id: int, user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    client = get_owned(db, client_id, user)
    if not client.company_logo or not exists(STORAGE_NAMESPACE, client.company_logo):
        raise HTTPException(status_code=404, detail="Company logo not found")
    content_type = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}.get(Path(client.company_logo).suffix.lower(), "application/octet-stream")
    return file_response(STORAGE_NAMESPACE, client.company_logo, content_type, inline=True)


@router.post("/{client_id}/archive")
def archive_client(client_id: int, user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    client = get_owned(db, client_id, user); client.is_archived = True; client.archived_at = datetime.utcnow(); db.commit()
    return serialize(client)


@router.post("/{client_id}/restore")
def restore_client(client_id: int, user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    client = get_owned(db, client_id, user); client.is_archived = False; client.archived_at = None; db.commit()
    return serialize(client)


@router.post("/{client_id}/contacts", status_code=status.HTTP_201_CREATED)
def add_contact(client_id: int, payload: ContactCreate, user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    client = get_owned(db, client_id, user)
    if payload.is_primary:
        db.query(ClientContact).filter_by(client_id=client.id).update({"is_primary": False})
    row = ClientContact(client_id=client.id, **payload.model_dump()); db.add(row)
    db.add(ClientCommunication(client_id=client.id, actor_id=user.id, communication_type="Contact", summary=f"Added contact {payload.name}")); db.commit(); db.refresh(row)
    return {"id": row.id, **payload.model_dump()}


@router.post("/{client_id}/communications", status_code=status.HTTP_201_CREATED)
def add_communication(client_id: int, payload: CommunicationCreate, user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    client = get_owned(db, client_id, user)
    row = ClientCommunication(client_id=client.id, actor_id=user.id, communication_type=payload.communication_type, summary=payload.summary)
    db.add(row); db.commit(); db.refresh(row)
    return {"id": row.id, "type": row.communication_type, "summary": row.summary, "actor": user.name, "created_at": row.created_at}


@router.post("/{client_id}/exhibitions", status_code=status.HTTP_201_CREATED)
def link_exhibition(client_id: int, payload: ExhibitionLink, user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    client = get_owned(db, client_id, user)
    exhibition = db.query(Exhibition).filter_by(id=payload.exhibition_id).first()
    if not exhibition: raise HTTPException(status_code=404, detail="Exhibition not found")
    if db.query(ClientExhibition).filter_by(client_id=client.id, exhibition_id=exhibition.id).first(): raise HTTPException(status_code=409, detail="Exhibition already linked")
    row = ClientExhibition(client_id=client.id, **payload.model_dump()); db.add(row); client.is_repeat_customer = db.query(ClientExhibition).filter_by(client_id=client.id).count() >= 1; db.commit()
    return {"id": row.id, "name": exhibition.name}


@router.post("/{client_id}/attachments", status_code=status.HTTP_201_CREATED)
async def upload_attachment(client_id: int, category: str = Query(pattern="^(Agreement|Brochure)$"), attachment: UploadFile = File(...), user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    client = get_owned(db, client_id, user)
    if attachment.content_type not in ALLOWED: raise HTTPException(status_code=415, detail="Use PDF, JPG, PNG, WebP, or DOCX files")
    content = await attachment.read()
    if not content or len(content) > 10 * 1024 * 1024: raise HTTPException(status_code=413, detail="File must be between 1 byte and 10 MB")
    suffix = Path(attachment.filename or "file").suffix.lower(); stored = f"{client.id}-{uuid.uuid4().hex}{suffix}"; write_bytes(STORAGE_NAMESPACE, stored, content, attachment.content_type)
    row = ClientAttachment(client_id=client.id, uploaded_by=user.id, category=category, original_name=Path(attachment.filename or "file").name, stored_name=stored, content_type=attachment.content_type, size_bytes=len(content)); db.add(row); db.flush()
    register_external_document(db, source_kind="client_attachment", source_id=row.id,
        source_path=CLIENT_UPLOADS / stored, original_name=row.original_name,
        content_type=row.content_type, size_bytes=row.size_bytes, uploaded_by=user.id,
        related_module="Client", related_record_id=client.id, document_type=category,
        client_id=client.id)
    db.add(ClientCommunication(client_id=client.id, actor_id=user.id, communication_type="Document", summary=f"Uploaded {category.lower()}: {row.original_name}")); db.commit(); db.refresh(row)
    return {"id": row.id, "name": row.original_name, "category": row.category}


@router.get("/{client_id}/attachments/{attachment_id}/download")
def download_attachment(client_id: int, attachment_id: int, user: User = Depends(require_role(["Sales Executive", "Sales Manager"])), db: Session = Depends(get_db)):
    get_owned(db, client_id, user); row = db.query(ClientAttachment).filter_by(id=attachment_id, client_id=client_id).first()
    if not row or not exists(STORAGE_NAMESPACE, row.stored_name): raise HTTPException(status_code=404, detail="File not found")
    return file_response(STORAGE_NAMESPACE, row.stored_name, row.content_type, row.original_name)
