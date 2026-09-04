"""Private B2 object storage with a local-development filesystem backend."""
from __future__ import annotations

import mimetypes
import os
import tempfile
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException, Response

from app.config import data_path, file_storage_backend


def _name(value: str) -> str:
    result = Path(value).name
    if not result or result in {".", ".."}:
        raise ValueError("Invalid stored file name")
    return result


def local_path(namespace: str, name: str) -> Path:
    root = data_path(namespace)
    root.mkdir(parents=True, exist_ok=True)
    return root / _name(name)


def _key(namespace: str, name: str) -> str:
    prefix = os.getenv("B2_KEY_PREFIX", "crm").strip().strip("/")
    return "/".join(x for x in (prefix,namespace.strip("/"),_name(name)) if x)


def _candidate_keys(namespace: str, name: str) -> tuple[str, ...]:
    """Return current and legacy B2 locations for a stored database filename.

    Files have previously been placed both below an application prefix and at
    the bucket/namespace root. Keep new writes on the configured canonical key,
    but allow existing database rows to resolve either layout.
    """
    prefix = os.getenv("B2_KEY_PREFIX", "crm").strip().strip("/")
    namespace = namespace.strip("/")
    filename = _name(name)
    keys = (
        _key(namespace, filename),
        "/".join(x for x in (namespace, filename) if x),
        "/".join(x for x in (prefix, filename) if x),
        filename,
    )
    return tuple(dict.fromkeys(keys))


def _is_missing_object(exc: Exception) -> bool:
    if isinstance(exc, KeyError):
        return True
    response = getattr(exc, "response", None)
    code = str(((response or {}).get("Error") or {}).get("Code") or "") if isinstance(response, dict) else ""
    return code in {"NoSuchKey", "404", "NotFound"}


@lru_cache(maxsize=4)
def _configured_client(key_id: str, application_key: str, endpoint: str, region: str):
    """Reuse the S3 client for identical B2 configuration.

    Creating a boto3 client performs credential/provider setup and connection-pool
    initialization. Reusing it keeps authenticated previews responsive while the
    configuration-keyed cache still allows a redeploy with changed credentials.
    """
    # A Backblaze account ID is 12 characters and works with parts of the
    # native B2 API, but it is not an S3-compatible Application Key ID.  Fail
    # early with an actionable message instead of surfacing B2's opaque
    # InvalidAccessKeyId response after an upload has started.
    if len(key_id) == 12:
        raise HTTPException(
            status_code=503,
            detail=(
                "Backblaze B2 is configured with an Account ID. Set B2_KEY_ID "
                "to the S3-compatible Application Key ID for this bucket."
            ),
        )
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError("boto3 is required when FILE_STORAGE_BACKEND=b2") from exc
    from botocore.config import Config

    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=key_id,
        aws_secret_access_key=application_key,
        region_name=region,
        config=Config(
            signature_version="s3v4",
            # Backblaze's S3-compatible endpoint expects the bucket in the
            # hostname. Path-style requests can be closed before B2 returns a
            # valid S3 error response, which makes uploads look like a generic
            # network failure.
            s3={"addressing_style": "virtual"},
            connect_timeout=10,
            read_timeout=30,
            retries={"max_attempts": 3, "mode": "standard"},
        ),
    )
    # B2 can reply to botocore's optional ``Expect: 100-continue`` upload
    # handshake without a status line. Python 3.14 correctly rejects that as
    # malformed HTTP before the object body is sent. Sending the body directly
    # is S3-compatible and avoids the failed handshake.
    def remove_expect_header(request, **_kwargs):
        if "Expect" in request.headers:
            del request.headers["Expect"]

    client.meta.events.register("before-sign.s3", remove_expect_header)
    return client


def _client():
    key_id = os.environ["B2_KEY_ID"].strip()
    # A Backblaze account ID is 12 characters and works with parts of the
    # native B2 API, but it is not an S3-compatible Application Key ID.  Fail
    # early with an actionable message instead of surfacing B2's opaque
    # InvalidAccessKeyId response after an upload has started.
    if len(key_id) == 12:
        raise HTTPException(
            status_code=503,
            detail=(
                "Backblaze B2 is configured with an Account ID. Set B2_KEY_ID "
                "to the S3-compatible Application Key ID for this bucket."
            ),
        )
    endpoint = os.environ["B2_ENDPOINT_URL"].strip().rstrip("/")
    # Backblaze signs S3 requests with the region embedded in its endpoint.
    endpoint_host = endpoint.split("://", 1)[-1].split("/", 1)[0]
    inferred_region = endpoint_host.removeprefix("s3.").removesuffix(".backblazeb2.com")
    region = os.getenv("B2_REGION", "").strip() or inferred_region
    return _configured_client(
        key_id,
        os.environ["B2_APPLICATION_KEY"].strip(),
        endpoint,
        region,
    )


def _provider_error(action: str, exc: Exception) -> HTTPException:
    """Return a useful, secret-safe storage error to API callers."""
    if isinstance(exc, HTTPException):
        return exc
    code = ""
    message = ""
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        error = response.get("Error") or {}
        code = str(error.get("Code") or "")
        message = str(error.get("Message") or "")
    if code in {"InvalidAccessKeyId", "SignatureDoesNotMatch", "AccessDenied"}:
        detail = "File storage authentication failed. Ask an administrator to verify the Backblaze B2 application key and bucket permissions."
    elif code in {"NoSuchBucket"}:
        detail = "The configured Backblaze B2 bucket was not found."
    elif code in {"RequestTimeout", "SlowDown"}:
        detail = "File storage is temporarily busy. Please try again."
    else:
        suffix = f" ({code}: {message})" if code and message else ""
        detail = f"File storage could not {action} the file{suffix}. Please try again or contact an administrator."
    return HTTPException(status_code=503, detail=detail)


def write_bytes(namespace: str, name: str, content: bytes, content_type: str | None = None) -> None:
    if file_storage_backend() == "local":
        local_path(namespace, name).write_bytes(content)
        return
    args = {"Bucket": os.environ["B2_BUCKET_NAME"], "Key": _key(namespace, name), "Body": content}
    if content_type:
        args["ContentType"] = content_type
    try:
        _client().put_object(**args)
    except Exception as exc:
        raise _provider_error("upload", exc) from exc


def read_bytes(namespace: str, name: str) -> bytes:
    if file_storage_backend() == "local":
        return local_path(namespace, name).read_bytes()
    client = _client()
    bucket = os.environ["B2_BUCKET_NAME"]
    last_missing = None
    for key in _candidate_keys(namespace, name):
        try:
            return client.get_object(Bucket=bucket, Key=key)["Body"].read()
        except Exception as exc:
            if _is_missing_object(exc):
                last_missing = exc
                continue
            raise _provider_error("download", exc) from exc
    raise FileNotFoundError(name) from last_missing


def exists(namespace: str, name: str) -> bool:
    if file_storage_backend() == "local":
        return local_path(namespace, name).is_file()
    client = _client()
    bucket = os.environ["B2_BUCKET_NAME"]
    for key in _candidate_keys(namespace, name):
        try:
            client.head_object(Bucket=bucket, Key=key)
            return True
        except Exception as exc:
            if _is_missing_object(exc):
                continue
            raise _provider_error("check", exc) from exc
    return False


def delete(namespace: str, name: str) -> None:
    if file_storage_backend() == "local":
        local_path(namespace, name).unlink(missing_ok=True)
    else:
        client = _client()
        bucket = os.environ["B2_BUCKET_NAME"]
        for key in _candidate_keys(namespace, name):
            try:
                client.delete_object(Bucket=bucket, Key=key)
            except Exception as exc:
                raise _provider_error("delete", exc) from exc


def copy(source_namespace: str, source_name: str, target_namespace: str, target_name: str,
         content_type: str | None = None) -> None:
    write_bytes(target_namespace, target_name, read_bytes(source_namespace, source_name), content_type)


def file_response(namespace, name, content_type=None, filename=None, inline=False, extra_headers=None):
    try:
        content = read_bytes(namespace, name)
    except FileNotFoundError as exc:
        raise HTTPException(404, "File not found") from exc
    inferred_media = mimetypes.guess_type(filename or name)[0]
    # Some legacy/migrated rows contain the generic binary MIME type. Prefer
    # the safe extension-derived type so browsers can render PDFs and images.
    # The filename is validated application data and is more reliable than
    # legacy MIME values imported from local storage. This is important for
    # Safari's inline PDF/image viewer.
    media = inferred_media or content_type
    media = media or "application/octet-stream"
    headers = dict(extra_headers or {})
    headers.setdefault("Cache-Control", "private, no-store")
    headers.setdefault("Content-Length", str(len(content)))
    headers.setdefault("X-Content-Type-Options", "nosniff")
    disposition = "inline" if inline else "attachment"
    if filename:
        safe_filename = Path(filename).name.replace('"', "")
        headers["Content-Disposition"] = f'{disposition}; filename="{safe_filename}"'
    elif inline:
        headers["Content-Disposition"] = "inline"
    return Response(content=content, media_type=media, headers=headers)


@contextmanager
def materialize(namespace: str, name: str):
    if file_storage_backend() == "local":
        yield local_path(namespace, name)
        return
    handle = tempfile.NamedTemporaryFile(suffix=Path(name).suffix, delete=False)
    path = Path(handle.name)
    try:
        handle.write(read_bytes(namespace, name))
        handle.close()
        yield path
    finally:
        handle.close()
        path.unlink(missing_ok=True)
