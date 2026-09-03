from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.document_files import resolve_document_version
from app.models import DocumentVersion


def test_resolver_repairs_stale_migrated_object_pointer(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    stale = DocumentVersion(
        document_id=1,
        version_number=1,
        original_name="approved-design.pdf",
        stored_name="missing-object.pdf",
        content_type="application/octet-stream",
        extension="pdf",
        size_bytes=120,
        uploaded_by=1,
    )
    available = DocumentVersion(
        document_id=2,
        version_number=1,
        original_name="approved-design.pdf",
        stored_name="available-object.pdf",
        content_type="application/pdf",
        extension="pdf",
        size_bytes=120,
        uploaded_by=1,
    )
    db.add_all([stale, available])
    db.commit()

    stored = {"available-object.pdf": b"%PDF-test"}
    monkeypatch.setattr("app.document_files.exists", lambda _namespace, name: name in stored)
    monkeypatch.setattr("app.document_files.read_bytes", lambda _namespace, name: stored[name])
    monkeypatch.setattr(
        "app.document_files.write_bytes",
        lambda _namespace, name, content, _content_type=None: stored.__setitem__(name, content),
    )

    resolved = resolve_document_version(db, stale)

    assert resolved.id == stale.id
    assert resolved.stored_name == "missing-object.pdf"
    assert stored["missing-object.pdf"] == b"%PDF-test"
    assert resolved.content_type == "application/pdf"
    db.close()
