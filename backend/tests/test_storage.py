from io import BytesIO

import pytest
from fastapi import HTTPException

from app import storage


def test_local_storage_round_trip(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "file_storage_backend", lambda: "local")
    monkeypatch.setattr(storage, "data_path", lambda namespace: tmp_path / namespace)

    storage.write_bytes("documents", "sample.pdf", b"pdf-data", "application/pdf")
    assert storage.exists("documents", "sample.pdf")
    assert storage.read_bytes("documents", "sample.pdf") == b"pdf-data"

    response = storage.file_response(
        "documents", "sample.pdf", "application/pdf", "Sample.pdf", inline=True
    )
    assert response.body == b"pdf-data"
    assert response.headers["content-disposition"] == 'inline; filename="Sample.pdf"'
    assert response.headers["content-length"] == str(len(b"pdf-data"))
    assert response.headers["cache-control"] == "private, no-store"

    storage.delete("documents", "sample.pdf")
    assert not storage.exists("documents", "sample.pdf")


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
    assert storage.read_bytes("documents", "sample.pdf") == b"pdf-data"
    storage.delete("documents", "sample.pdf")
    assert not storage.exists("documents", "sample.pdf")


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


def test_file_response_infers_preview_type_for_migrated_generic_mime(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "file_storage_backend", lambda: "local")
    monkeypatch.setattr(storage, "data_path", lambda namespace: tmp_path / namespace)
    storage.write_bytes("documents", "legacy.pdf", b"%PDF-legacy")

    response = storage.file_response(
        "documents", "legacy.pdf", "application/octet-stream", "Migrated.pdf", inline=True
    )

    assert response.media_type == "application/pdf"
    assert response.body == b"%PDF-legacy"
