import json
from typing import Any

from fastapi import Request
from sqlalchemy.orm import Session

from app.models import SystemAuditEvent, User


def _json(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(value, default=str, ensure_ascii=False)


def record_audit(
    db: Session,
    *,
    module: str,
    action: str,
    user: User | None = None,
    request: Request | None = None,
    old_value: Any = None,
    new_value: Any = None,
    status: str = "Success",
) -> SystemAuditEvent:
    event = SystemAuditEvent(
        user_id=user.id if user else None,
        user_email=user.email if user else None,
        module=module,
        action=action,
        old_value=_json(old_value),
        new_value=_json(new_value),
        status=status,
        ip_address=request.client.host if request and request.client else None,
        device=request.headers.get("user-agent", "")[:255] if request else None,
    )
    db.add(event)
    db.flush()
    if not event.log_code:
        event.log_code = f"AUD-{event.id:09d}"
    return event
