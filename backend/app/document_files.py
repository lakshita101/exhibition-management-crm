"""Resolve document files safely, including legacy rows migrated to B2."""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import DocumentVersion
from app.storage import exists, read_bytes, write_bytes


def resolve_document_version(db: Session, version: DocumentVersion | None) -> DocumentVersion:
    if version is None:
        raise HTTPException(status_code=404, detail="File not found")
    if exists("document_storage", version.stored_name):
        return version

    query = db.query(DocumentVersion).filter(
        DocumentVersion.original_name == version.original_name,
        DocumentVersion.extension == version.extension,
    )
    if version.size_bytes:
        query = query.filter(DocumentVersion.size_bytes == version.size_bytes)
    for candidate in query.order_by(DocumentVersion.id.desc()).all():
        if candidate.id != version.id and exists("document_storage", candidate.stored_name):
            # Preserve this row's unique key and restore its missing object from an
            # exact legacy duplicate. Repointing would violate the database unique
            # constraint while the candidate row still owns its storage key.
            write_bytes(
                "document_storage",
                version.stored_name,
                read_bytes("document_storage", candidate.stored_name),
                candidate.content_type or version.content_type,
            )
            if candidate.content_type:
                version.content_type = candidate.content_type
            db.flush()
            return version
    raise HTTPException(status_code=404, detail="File not found")
