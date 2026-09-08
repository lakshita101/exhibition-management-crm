import hashlib
from types import SimpleNamespace
from unittest.mock import patch

from app.routers import governance


def test_postgres_backup_uses_custom_dump_and_existing_b2_storage():
    record = SimpleNamespace(backup_code="BKP-0000001", file_name=None, size_bytes=None,
                             checksum=None, status="Running", completed_at=None)
    uploaded = {}

    def fake_run(command, args):
        assert command == "pg_dump"
        assert "--format=custom" in args
        target = args[args.index("--file") + 1]
        with open(target, "wb") as handle:
            handle.write(b"postgres-custom-archive")

    def fake_write(namespace, name, content, content_type):
        uploaded.update(namespace=namespace, name=name, content=content, content_type=content_type)

    with patch.object(governance, "DATABASE_URL", "postgresql://crm:secret@db.example/crm"), \
         patch.object(governance, "_run_postgres_tool", side_effect=fake_run), \
         patch.object(governance, "write_bytes", side_effect=fake_write):
        governance._backup_database(None, record)

    assert uploaded["namespace"] == governance.BACKUP_STORAGE
    assert uploaded["name"].endswith(".dump")
    assert uploaded["content"] == b"postgres-custom-archive"
    assert record.checksum == hashlib.sha256(uploaded["content"]).hexdigest()
    assert record.status == "Completed"


def test_postgres_restore_command_is_atomic_and_cleans_existing_schema():
    calls = []
    with patch.object(governance, "DATABASE_URL", "postgresql://crm:secret@db.example/crm"), \
         patch.object(governance, "_run_postgres_tool", side_effect=lambda command, args: calls.append((command, args))):
        governance._restore_postgres(b"postgres-custom-archive")
    command, args = calls[0]
    assert command == "pg_restore"
    assert {"--clean", "--if-exists", "--single-transaction", "--exit-on-error"}.issubset(args)
