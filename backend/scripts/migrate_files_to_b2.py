"""Copy existing local CRM application files to the configured private B2 bucket.

The command is non-destructive: local source files are never changed or removed.
It defaults to a preflight listing; pass --execute to upload and verify every file.
"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import data_path
from app import storage


NAMESPACES = (
    "document_storage",
    "client_uploads",
    "booth_uploads",
    "lead_uploads",
    "exhibition_uploads",
    "quotation_uploads",
    "uploads",
    "branding_uploads",
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    required = ("B2_BUCKET_NAME", "B2_ENDPOINT_URL", "B2_KEY_ID", "B2_APPLICATION_KEY")
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise SystemExit("Missing B2 configuration: " + ", ".join(missing))

    files = []
    for namespace in NAMESPACES:
        root = data_path(namespace)
        if root.is_dir():
            files.extend((namespace, path) for path in root.iterdir() if path.is_file())
    print(f"Preflight: {len(files)} local application file(s) found.")
    if not args.execute:
        print("No files changed. Re-run with --execute to copy and verify them in B2.")
        return

    original_backend = os.environ.get("FILE_STORAGE_BACKEND")
    try:
        os.environ["FILE_STORAGE_BACKEND"] = "b2"
        for namespace, path in files:
            content = path.read_bytes()
            storage.write_bytes(namespace, path.name, content)
            if storage.read_bytes(namespace, path.name) != content:
                raise RuntimeError(f"B2 verification failed for {namespace}/{path.name}")
    finally:
        if original_backend is None:
            os.environ.pop("FILE_STORAGE_BACKEND", None)
        else:
            os.environ["FILE_STORAGE_BACKEND"] = original_backend
    print(f"Copied and verified {len(files)} file(s). Local source files were unchanged.")


if __name__ == "__main__":
    main()
