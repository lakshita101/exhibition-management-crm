from io import BytesIO

import pytest
from fastapi import HTTPException

from app import storage


def test_b2_storage_round_trip_uses_private_object_api(monkeypatch):
    objects = {}

    class FakeClient:
        def put_object(self, **kwargs):
            objects[(kwargs["Bucket"], kwargs["Key"])] = kwargs["Body"]

        def get_object(self, **kwargs):
            return {"Body": BytesIO(objects[(kwargs["Bucket"], kwargs["Key"])])}

        def head_object(self, **kwargs):
            if (kwargs["Bucket"], kwargs["Key"]) not in objects:
                raise KeyError(kwargs["Key"])

        def delete_object(self, **kwargs):
            objects.pop((kwargs["Bucket"], kwargs["Key"]), None)

    monkeypatch.setattr(storage, "file_storage_backend", lambda: "b2")
    monkeypatch.setattr(storage, "_client", lambda: FakeClient())
    monkeypatch.setenv("B2_BUCKET_NAME", "private-crm")
    monkeypatch.setenv("B2_KEY_PREFIX", "crm/test")

    storage.write_bytes("documents", "sample.pdf", b"pdf-data", "application/pdf")
    assert objects[("private-crm", "crm/test/documents/sample.pdf")] == b"pdf-data"
    assert storage.exists("documents", "sample.pdf")
    preview = storage.file_response(
        "documents", "sample.pdf", "application/pdf", "Sample.pdf", inline=True
    )
    download = storage.file_response(
        "documents", "sample.pdf", "application/pdf", "Sample.pdf"
    )
    assert preview.body == download.body == b"pdf-data"
    assert preview.headers["content-disposition"] == 'inline; filename="Sample.pdf"'
    assert download.headers["content-disposition"] == 'attachment; filename="Sample.pdf"'
    storage.delete("documents", "sample.pdf")
    assert not storage.exists("documents", "sample.pdf")


def test_production_prefix_uses_the_same_retrieval_logic(monkeypatch):
    monkeypatch.setenv("B2_KEY_PREFIX", "crm/production")

    assert storage._key("document_storage", "stored.pdf") == "crm/production/document_storage/stored.pdf"
    assert storage._candidate_keys("document_storage", "stored.pdf") == (
        "crm/production/document_storage/stored.pdf",
        "crm/document_storage/stored.pdf",
        "crm/production/stored.pdf",
        "crm/stored.pdf",
        "document_storage/stored.pdf",
        "stored.pdf",
    )


def test_production_prefix_reads_file_uploaded_under_shared_parent_prefix(monkeypatch):
    objects = {("private-crm", "crm/document_storage/design_versions_test.pdf"): b"%PDF-shared"}

    class FakeClient:
        def get_object(self, **kwargs):
            return {"Body": BytesIO(objects[(kwargs["Bucket"], kwargs["Key"])])}

    monkeypatch.setattr(storage, "_client", lambda: FakeClient())
    monkeypatch.setenv("B2_BUCKET_NAME", "private-crm")
    monkeypatch.setenv("B2_KEY_PREFIX", "crm/production")

    response = storage.file_response(
        "document_storage", "design_versions_test.pdf",
        "application/pdf", "design_versions_test.pdf", inline=True,
    )

    assert response.body == b"%PDF-shared"
    assert response.headers["content-disposition"] == 'inline; filename="design_versions_test.pdf"'


def test_local_backend_is_rejected(monkeypatch):
    monkeypatch.setenv("FILE_STORAGE_BACKEND", "local")

    with pytest.raises(RuntimeError, match="must be b2"):
        storage.file_storage_backend()


@pytest.mark.parametrize(
    "legacy_key",
    [
        "documents/legacy.pdf",
        "crm/test/legacy.pdf",
        "legacy.pdf",
    ],
)
def test_b2_preview_and_download_resolve_existing_legacy_locations(monkeypatch, legacy_key):
    objects = {("private-crm", legacy_key): b"%PDF-existing"}

    class FakeClient:
        def get_object(self, **kwargs):
            return {"Body": BytesIO(objects[(kwargs["Bucket"], kwargs["Key"])])}

        def head_object(self, **kwargs):
            if (kwargs["Bucket"], kwargs["Key"]) not in objects:
                raise KeyError(kwargs["Key"])

    monkeypatch.setattr(storage, "file_storage_backend", lambda: "b2")
    monkeypatch.setattr(storage, "_client", lambda: FakeClient())
    monkeypatch.setenv("B2_BUCKET_NAME", "private-crm")
    monkeypatch.setenv("B2_KEY_PREFIX", "crm/test")

    assert storage.exists("documents", "legacy.pdf")
    download = storage.file_response(
        "documents", "legacy.pdf", "application/pdf", "Legacy.pdf"
    )
    preview = storage.file_response(
        "documents", "legacy.pdf", "application/pdf", "Legacy.pdf", inline=True
    )

    assert download.body == b"%PDF-existing"
    assert download.headers["content-disposition"] == 'attachment; filename="Legacy.pdf"'
    assert preview.body == b"%PDF-existing"
    assert preview.headers["content-disposition"] == 'inline; filename="Legacy.pdf"'


def test_b2_rejects_account_id_instead_of_application_key_id(monkeypatch):
    monkeypatch.setenv("B2_KEY_ID", "123456789012")

    with pytest.raises(HTTPException) as error:
        storage._client()

    assert error.value.status_code == 503
    assert "Account ID" in error.value.detail
    assert "Application Key ID" in error.value.detail


def test_file_response_infers_preview_type_for_migrated_generic_mime(monkeypatch):
    monkeypatch.setattr(storage, "read_bytes", lambda namespace, name: b"%PDF-legacy")

    response = storage.file_response(
        "documents", "legacy.pdf", "application/octet-stream", "Migrated.pdf", inline=True
    )

    assert response.media_type == "application/pdf"
    assert response.body == b"%PDF-legacy"
