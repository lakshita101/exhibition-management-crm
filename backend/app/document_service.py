import shutil
from pathlib import Path
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models import (
    Booth, BoothAttachment, BusinessDocument, Client, ClientAttachment,
    DocumentAuditLog, DocumentVersion, ExhibitionAttachment, LeadAttachment,
)

DOCUMENT_STORAGE = Path(__file__).resolve().parents[1] / "document_storage"
DOCUMENT_STORAGE.mkdir(parents=True, exist_ok=True)
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".jpg", ".jpeg", ".png", ".zip"}


def source_marker(source_kind: str, source_id: int) -> str:
    return f"source:{source_kind}:{source_id}"


def register_external_document(
    db: Session, *, source_kind: str, source_id: int, source_path: Path,
    original_name: str, content_type: str, size_bytes: int, uploaded_by: int,
    related_module: str, related_record_id: int | None, document_type: str,
    client_id: int | None = None, created_at=None,
):
    marker = source_marker(source_kind, source_id)
    existing = db.query(BusinessDocument).filter(BusinessDocument.tags.ilike(f"%{marker}%")).first()
    if existing:
        return existing
    extension = Path(original_name).suffix.lower() or source_path.suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS or not source_path.is_file():
        return None
    stored_name = f"{uuid4().hex}{extension}"
    shutil.copy2(source_path, DOCUMENT_STORAGE / stored_name)
    document_values = dict(
        name=Path(original_name).stem or original_name,
        document_type=document_type,
        description=f"Uploaded from {related_module}",
        tags=f"{marker},uploaded,{related_module.lower()}",
        related_module=related_module,
        related_record_id=related_record_id,
        client_id=client_id,
        uploaded_by=uploaded_by,
    )
    if created_at is not None:
        document_values.update(created_at=created_at, updated_at=created_at)
    row = BusinessDocument(**document_values)
    db.add(row)
    db.flush()
    row.document_code = f"DOC-{row.id:06d}"
    version_values = dict(
        document_id=row.id, version_number=1, original_name=original_name,
        stored_name=stored_name, content_type=content_type,
        extension=extension, size_bytes=size_bytes, uploaded_by=uploaded_by,
    )
    audit_values = dict(
        document_id=row.id, actor_id=uploaded_by, action="synchronized_from_upload",
        details=f'{{"source":"{source_kind}","source_id":{source_id}}}',
    )
    if created_at is not None:
        version_values["created_at"] = created_at
        audit_values["created_at"] = created_at
    db.add(DocumentVersion(**version_values))
    db.add(DocumentAuditLog(**audit_values))
    return row


def archive_external_document(db: Session, source_kind: str, source_id: int):
    marker = source_marker(source_kind, source_id)
    row = db.query(BusinessDocument).filter(BusinessDocument.tags.ilike(f"%{marker}%")).first()
    if row:
        row.is_archived = True
    return row


def reconcile_uploaded_documents(db: Session) -> int:
    """Register module uploads in the central library without duplicating files."""
    before = db.query(BusinessDocument).count()
    base = Path(__file__).resolve().parents[1]
    for attachment in db.query(LeadAttachment).all():
        client = db.query(Client).filter(Client.converted_from_lead_id == attachment.lead_id).first()
        register_external_document(
            db, source_kind="lead_attachment", source_id=attachment.id,
            source_path=base / "lead_uploads" / attachment.stored_name,
            original_name=attachment.original_name, content_type=attachment.content_type,
            size_bytes=attachment.size_bytes, uploaded_by=attachment.uploaded_by,
            related_module="Lead", related_record_id=attachment.lead_id,
            document_type="Agreement", client_id=client.id if client else None,
            created_at=attachment.created_at,
        )
    for attachment in db.query(ClientAttachment).all():
        register_external_document(
            db, source_kind="client_attachment", source_id=attachment.id,
            source_path=base / "client_uploads" / attachment.stored_name,
            original_name=attachment.original_name, content_type=attachment.content_type,
            size_bytes=attachment.size_bytes, uploaded_by=attachment.uploaded_by,
            related_module="Client", related_record_id=attachment.client_id,
            document_type=attachment.category if attachment.category in {"Agreement", "Brochure"} else "Agreement",
            client_id=attachment.client_id, created_at=attachment.created_at,
        )
    for attachment in db.query(ExhibitionAttachment).all():
        register_external_document(
            db, source_kind="exhibition_attachment", source_id=attachment.id,
            source_path=base / "exhibition_uploads" / attachment.stored_name,
            original_name=attachment.original_name, content_type=attachment.content_type,
            size_bytes=attachment.size_bytes, uploaded_by=attachment.uploaded_by,
            related_module="Exhibition", related_record_id=attachment.exhibition_id,
            document_type="Brochure" if attachment.category == "Brochure" else "Booth Design",
            created_at=attachment.created_at,
        )
    for attachment in db.query(BoothAttachment).all():
        booth = db.query(Booth).filter(Booth.id == attachment.booth_id).first() if attachment.booth_id else None
        register_external_document(
            db, source_kind="booth_attachment", source_id=attachment.id,
            source_path=base / "booth_uploads" / attachment.stored_name,
            original_name=attachment.original_name, content_type=attachment.content_type,
            size_bytes=attachment.size_bytes, uploaded_by=attachment.uploaded_by,
            related_module="Booth", related_record_id=attachment.booth_id,
            document_type="Booth Design", client_id=booth.assigned_client_id if booth else None,
            created_at=attachment.created_at,
        )
    db.commit()
    return db.query(BusinessDocument).count() - before
