import json
import os
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_role
from app.document_files import resolve_document_version
from app.models import BusinessDocument, Client, DocumentAuditLog, DocumentVersion, User
from app.storage import delete as delete_file, file_response, write_bytes

router = APIRouter(prefix="/api/documents", tags=["Document Management"])
ROLES = ["Sales Executive", "Sales Manager", "Finance Team", "Design Team", "Administrator", "Managing Director"]
TYPES = ["Quotation", "Contract", "Invoice", "Agreement", "Brochure", "Booth Design", "Company Certificate", "Payment Receipt"]
MODULES = ["General", "Lead", "Client", "Exhibition", "Booth", "Quotation", "Invoice", "Payment"]
EXTENSIONS = {".pdf", ".docx", ".xlsx", ".jpg", ".jpeg", ".png", ".zip"}
MIME_TYPES = {
    ".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg", ".png": "image/png", ".zip": "application/zip",
}
FINANCE_TYPES = {"Invoice", "Contract", "Payment Receipt"}
STORAGE_NAMESPACE = "document_storage"


def max_bytes():
    try: return max(1, int(os.getenv("DOCUMENT_MAX_UPLOAD_MB", "10"))) * 1024 * 1024
    except ValueError: return 10 * 1024 * 1024


def scoped_query(db: Session, user: User):
    query = db.query(BusinessDocument)
    if user.role.name in {"Administrator", "Managing Director"}: return query
    if user.role.name == "Finance Team": return query.filter(BusinessDocument.document_type.in_(FINANCE_TYPES))
    if user.role.name == "Sales Manager": return query.filter(BusinessDocument.document_type.notin_(FINANCE_TYPES - {"Contract"}))
    if user.role.name == "Design Team": return query.filter(BusinessDocument.document_type == "Booth Design")
    return query.outerjoin(Client, BusinessDocument.client_id == Client.id).filter(
        or_(BusinessDocument.uploaded_by == user.id, Client.assigned_to == user.id)
    )


def get_document(db, document_id, user):
    row = scoped_query(db, user).filter(BusinessDocument.id == document_id).first()
    if not row: raise HTTPException(status_code=404, detail="Document not found")
    return row


def can_modify(row, user):
    if user.role.name == "Administrator": return
    if user.role.name == "Sales Manager" and row.document_type not in FINANCE_TYPES: return
    if user.role.name == "Finance Team" and row.document_type in FINANCE_TYPES: return
    if user.role.name == "Design Team" and row.document_type == "Booth Design" and row.uploaded_by == user.id: return
    if user.role.name == "Sales Executive" and row.uploaded_by == user.id: return
    raise HTTPException(status_code=403, detail="You cannot modify this document")


def may_modify(row, user):
    return user.role.name == "Administrator" or (user.role.name == "Sales Manager" and row.document_type not in FINANCE_TYPES) or \
        (user.role.name == "Finance Team" and row.document_type in FINANCE_TYPES) or (user.role.name == "Design Team" and row.document_type == "Booth Design" and row.uploaded_by == user.id) or (user.role.name == "Sales Executive" and row.uploaded_by == user.id)


def audit(db, row, user, action, details=None):
    db.add(DocumentAuditLog(document_id=row.id, actor_id=user.id, action=action, details=json.dumps(details) if details else None))


def validate_content(extension, content):
    if extension == ".pdf" and not content.startswith(b"%PDF-"): return False
    if extension in {".docx", ".xlsx", ".zip"} and not content.startswith(b"PK"): return False
    if extension in {".jpg", ".jpeg"} and not content.startswith(b"\xff\xd8\xff"): return False
    if extension == ".png" and not content.startswith(b"\x89PNG\r\n\x1a\n"): return False
    return True


async def store_file(upload: UploadFile):
    original = Path(upload.filename or "document").name
    extension = Path(original).suffix.lower()
    if extension not in EXTENSIONS: raise HTTPException(status_code=422, detail="Allowed formats: PDF, DOCX, XLSX, JPG, PNG and ZIP")
    content = await upload.read(max_bytes() + 1)
    if len(content) > max_bytes(): raise HTTPException(status_code=413, detail=f"File exceeds the {max_bytes() // 1024 // 1024} MB upload limit")
    if not content: raise HTTPException(status_code=422, detail="The uploaded file is empty")
    if not validate_content(extension, content): raise HTTPException(status_code=422, detail="File content does not match its extension")
    stored = f"{uuid4().hex}{extension}"
    write_bytes(STORAGE_NAMESPACE, stored, content, MIME_TYPES[extension])
    return original, stored, MIME_TYPES[extension], extension, len(content)


def serialize(db, row, user, detail=False):
    version = db.query(DocumentVersion).filter_by(document_id=row.id, version_number=row.current_version).first()
    result = {"id": row.id, "document_id": row.document_code, "name": row.name, "document_type": row.document_type,
              "description": row.description, "tags": [x.strip() for x in (row.tags or "").split(",") if x.strip()],
              "related_module": row.related_module, "related_record_id": row.related_record_id, "client_id": row.client_id,
              "client": row.client.company_name if row.client else None, "current_version": row.current_version,
              "filename": version.original_name if version else None, "content_type": version.content_type if version else None,
              "size_bytes": version.size_bytes if version else 0, "can_preview": bool(version and version.extension in {".pdf", ".jpg", ".jpeg", ".png"}),
              "uploaded_by": row.uploader.name, "uploaded_by_id": row.uploaded_by, "can_modify": may_modify(row, user),
              "is_archived": row.is_archived, "created_at": row.created_at, "updated_at": row.updated_at}
    if detail:
        result["versions"] = [{"id": x.id, "version": x.version_number, "filename": x.original_name, "content_type": x.content_type,
                               "size_bytes": x.size_bytes, "uploaded_by": x.uploader.name, "created_at": x.created_at}
                              for x in db.query(DocumentVersion).filter_by(document_id=row.id).order_by(DocumentVersion.version_number.desc()).all()]
        result["audit"] = [{"action": x.action, "actor": x.actor.name, "details": json.loads(x.details) if x.details else None, "created_at": x.created_at}
                           for x in db.query(DocumentAuditLog).filter_by(document_id=row.id).order_by(DocumentAuditLog.created_at.desc()).all()]
    return result


@router.get("/options")
def options(user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    clients = db.query(Client).filter_by(is_archived=False)
    if user.role.name == "Sales Executive": clients = clients.filter(Client.assigned_to == user.id)
    allowed_types = ["Booth Design"] if user.role.name == "Design Team" else [x for x in TYPES if user.role.name != "Finance Team" or x in FINANCE_TYPES]
    return {"types": allowed_types, "modules": MODULES, "max_upload_mb": max_bytes() // 1024 // 1024,
            "clients": [{"id": x.id, "name": x.company_name, "code": x.client_code} for x in clients.order_by(Client.company_name).all()]}


@router.get("")
def list_documents(search: str | None = None, document_type: str | None = None, related_module: str | None = None,
                   archived: bool = False, user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    query = scoped_query(db, user).filter(BusinessDocument.is_archived.is_(archived))
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(or_(BusinessDocument.document_code.ilike(term), BusinessDocument.name.ilike(term),
                                 BusinessDocument.tags.ilike(term), BusinessDocument.description.ilike(term)))
    if document_type: query = query.filter(BusinessDocument.document_type == document_type)
    if related_module: query = query.filter(BusinessDocument.related_module == related_module)
    return [serialize(db, row, user) for row in query.order_by(BusinessDocument.updated_at.desc()).all()]


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_document(name: str = Form(...), document_type: str = Form(...), description: str = Form(""), tags: str = Form(""),
                          related_module: str = Form("General"), related_record_id: int | None = Form(None), client_id: int | None = Form(None),
                          attachment: UploadFile = File(...), user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    if document_type not in TYPES or related_module not in MODULES: raise HTTPException(status_code=422, detail="Invalid document classification")
    if user.role.name == "Finance Team" and document_type not in FINANCE_TYPES: raise HTTPException(status_code=403, detail="Finance can upload financial documents only")
    if client_id:
        client = db.query(Client).filter_by(id=client_id, is_archived=False).first()
        if not client: raise HTTPException(status_code=404, detail="Client not found")
        if user.role.name == "Sales Executive" and client.assigned_to != user.id: raise HTTPException(status_code=403, detail="Client is not assigned to you")
    original, stored, mime, extension, size = await store_file(attachment)
    clean_name = re.sub(r"\s+", " ", name).strip()
    if not clean_name: delete_file(STORAGE_NAMESPACE, stored); raise HTTPException(status_code=422, detail="Document name is required")
    row = BusinessDocument(name=clean_name, document_type=document_type, description=description.strip() or None, tags=tags.strip() or None,
                           related_module=related_module, related_record_id=related_record_id, client_id=client_id, uploaded_by=user.id)
    db.add(row); db.flush(); row.document_code = f"DOC-{row.id:06d}"
    db.add(DocumentVersion(document_id=row.id, version_number=1, original_name=original, stored_name=stored, content_type=mime,
                           extension=extension, size_bytes=size, uploaded_by=user.id))
    audit(db, row, user, "uploaded", {"version": 1, "filename": original}); db.commit(); db.refresh(row)
    return serialize(db, row, user, True)


@router.get("/{document_id}")
def detail(document_id: int, user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    return serialize(db, get_document(db, document_id, user), user, True)


@router.post("/{document_id}/versions")
async def new_version(document_id: int, attachment: UploadFile = File(...), user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    row = get_document(db, document_id, user); can_modify(row, user)
    original, stored, mime, extension, size = await store_file(attachment)
    number = row.current_version + 1
    db.add(DocumentVersion(document_id=row.id, version_number=number, original_name=original, stored_name=stored, content_type=mime,
                           extension=extension, size_bytes=size, uploaded_by=user.id))
    row.current_version = number; row.updated_at = datetime.utcnow(); audit(db, row, user, "new_version", {"version": number, "filename": original})
    db.commit(); return serialize(db, row, user, True)


def version_row(db, row, version_id=None):
    query = db.query(DocumentVersion).filter_by(document_id=row.id)
    version = query.filter_by(id=version_id).first() if version_id else query.filter_by(version_number=row.current_version).first()
    if not version: raise HTTPException(status_code=404, detail="Document version not found")
    return version


@router.get("/{document_id}/download")
def download(document_id: int, version_id: int | None = Query(None), user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    row = get_document(db, document_id, user); version = resolve_document_version(db, version_row(db, row, version_id)); audit(db, row, user, "downloaded", {"version": version.version_number}); db.commit()
    return file_response(STORAGE_NAMESPACE, version.stored_name, version.content_type, version.original_name)


@router.get("/{document_id}/preview")
def preview(document_id: int, version_id: int | None = Query(None), user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    row = get_document(db, document_id, user); version = resolve_document_version(db, version_row(db, row, version_id)); db.commit()
    if version.extension not in {".pdf", ".jpg", ".jpeg", ".png"}: raise HTTPException(status_code=415, detail="Preview is available for PDF, JPG and PNG files")
    return file_response(STORAGE_NAMESPACE, version.stored_name, version.content_type, version.original_name, inline=True)


@router.post("/{document_id}/archive")
def archive(document_id: int, user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    row = get_document(db, document_id, user); can_modify(row, user); row.is_archived = True; row.archived_at = datetime.utcnow(); audit(db, row, user, "archived"); db.commit(); return serialize(db, row, user)


@router.post("/{document_id}/restore")
def restore(document_id: int, user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    row = get_document(db, document_id, user); can_modify(row, user); row.is_archived = False; row.archived_at = None; audit(db, row, user, "restored"); db.commit(); return serialize(db, row, user)
