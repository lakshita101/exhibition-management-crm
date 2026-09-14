import datetime
import hashlib
import json
import os
import base64
import sqlite3
import csv
import re
import subprocess
import tempfile
from io import StringIO
from decimal import Decimal
from typing import Literal
from cryptography.fernet import Fernet
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, joinedload

from app.audit import record_audit
from app.database import DATABASE_URL, SessionLocal, engine, get_db
from app.dependencies import get_current_user, require_permission, require_role
from app.models import (
    BackupRecord, Booth, BoothBooking, Client, ClientQuotation, DesignRequest, DesignTask, Exhibition, Invoice, InvoicePayment, Lead, LookupValue,
    LeadFollowUp, Permission, Role, RolePermission, SalesTarget, SalesTask, SystemAuditEvent,
    SystemSetting, SystemTemplate, User,
)
from app.rbac import effective_permission_codes
from app.config import data_path, settings_encryption_secret
from app.storage import delete as delete_file, file_response, read_bytes, write_bytes

router = APIRouter(prefix="/api", tags=["Part 4 Governance"])
ADMIN = Depends(require_permission("settings.update"))


def encrypt_setting(value: object) -> str:
    secret = settings_encryption_secret()
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())
    return "fernet:" + Fernet(key).encrypt(json.dumps(value, default=str).encode()).decode()


def response(data=None, message="Success"):
    return {"success": True, "message": message, "data": data, "error_details": None}


def _audit_value(value):
    if not value:
        return None
    if not isinstance(value, str):
        return value
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return value


_AUDIT_BUSINESS_LABELS = {
    "company_name": "Company Name", "company": "Company Name", "client_name": "Client Name",
    "request": "Design No.", "request_code": "Design No.", "quotation": "Quotation No.",
    "quote_number": "Quotation No.", "invoice": "Invoice No.", "invoice_number": "Invoice No.",
    "lead": "Lead No.", "lead_code": "Lead No.", "client_code": "Client No.",
    "document_code": "Document No.", "task_code": "Task No.", "booth_number": "Booth No.",
    "exhibition_name": "Exhibition", "status": "Status", "stage": "Stage", "reason": "Reason",
    "comments": "Comments", "feedback": "Feedback", "notes": "Notes", "details": "Details",
    "version": "Version", "role": "Role", "name": "Name", "action": "Action",
}
_AUDIT_TECHNICAL_KEYS = {
    "path", "route", "endpoint", "url", "uri", "method", "payload", "request_body", "response_body",
    "query", "query_params", "headers", "database", "database_field", "table", "column", "model",
    "user_id", "client_id", "lead_id", "quotation_id", "invoice_id", "design_request_id", "record_id",
    "access_token", "refresh_token", "token", "secret", "password", "api_key",
}
_AUDIT_TECHNICAL_TEXT = re.compile(
    r"(?:^|\s)(?:GET|POST|PUT|PATCH|DELETE)\s+/|(?:^|[\s\"'])/(?:api|auth)/|"
    r"https?://(?:localhost|127\.0\.0\.1)|\b(?:SELECT|INSERT|UPDATE|DELETE)\s+\w+\s+(?:FROM|INTO|SET)\b",
    re.IGNORECASE,
)


def _safe_audit_text(value):
    """Return business text only; never expose routes, credentials or developer payloads."""
    if isinstance(value, (dict, list, tuple, set)):
        return None
    text = str(value).strip()
    if not text or _AUDIT_TECHNICAL_TEXT.search(text):
        return None
    return text


def _audit_display(value):
    """Turn stored audit payloads into allowlisted, business-readable text."""
    value = _audit_value(value)
    if value in (None, "", {}, []):
        return "—"
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            normalized_key = str(key).strip().lower()
            if normalized_key in _AUDIT_TECHNICAL_KEYS or normalized_key not in _AUDIT_BUSINESS_LABELS:
                continue
            items = item if isinstance(item, list) else [item]
            rendered = ", ".join(filter(None, (_safe_audit_text(entry) for entry in items)))
            if rendered:
                parts.append(f"{_AUDIT_BUSINESS_LABELS[normalized_key]}: {rendered}")
        return " | ".join(parts) or "—"
    if isinstance(value, list):
        rendered = ", ".join(filter(None, (_safe_audit_text(item) for item in value)))
        return rendered or "—"
    return _safe_audit_text(value) or "—"


def _audit_action(action, module):
    match = re.match(r"^(POST|PUT|PATCH|DELETE|GET)\s+(.+)$", action or "")
    if not match:
        return (_safe_audit_text((action or "Activity recorded").replace("_", " ")) or "Activity Recorded")
    method, path = match.groups()
    detail = path.rstrip("/").split("/")[-1].replace("-", " ")
    verbs = {"POST": "Created or submitted", "PUT": "Updated", "PATCH": "Updated", "DELETE": "Deleted", "GET": "Viewed"}
    if path.endswith("/run") and "report" in path:
        return "Report Generated"
    return f"{verbs[method]} {detail if not detail.isdigit() else module.rstrip('s')}"


def _audit_identifier(old_value, new_value):
    values = [_audit_value(new_value), _audit_value(old_value)]
    keys = ("request", "request_code", "quotation", "quote_number", "invoice", "invoice_number", "lead", "lead_code", "client_code", "document_code", "task_code")
    for value in values:
        if isinstance(value, dict):
            for key in keys:
                if value.get(key):
                    return _safe_audit_text(value[key]) or "—"
    return "—"


def _audit_company(old_value, new_value):
    for value in (_audit_value(new_value), _audit_value(old_value)):
        if isinstance(value, dict):
            for key in ("company_name", "company", "client_name", "client"):
                if value.get(key):
                    return _safe_audit_text(value[key]) or "—"
    return "—"


def _audit_reason(old_value, new_value):
    for value in (_audit_value(new_value), _audit_value(old_value)):
        if isinstance(value, dict):
            for key in ("reason", "comments", "feedback", "notes", "details"):
                if value.get(key):
                    return _safe_audit_text(value[key]) or "—"
    return "—"


def _audit_device(user_agent):
    if not user_agent:
        return "—"
    browser = "Safari" if "Safari" in user_agent and "Chrome" not in user_agent else "Chrome" if "Chrome" in user_agent else "Browser"
    platform = "macOS" if "Macintosh" in user_agent else "Windows" if "Windows" in user_agent else "Mobile" if "Mobile" in user_agent else "Unknown device"
    return f"{browser} on {platform}"


def serialize_audit_event(event, user_name=None):
    """Return the business-facing audit record.

    Raw routes, request payloads, IP addresses and user-agent strings remain in
    the immutable database record for security investigation, but are never
    exposed through the normal CRM audit API.
    """
    old_value, new_value = _audit_value(event.old_value), _audit_value(event.new_value)
    performed_by = user_name or event.user_email or "System"
    action = _audit_action(event.action, event.module)
    old_display = _audit_display(old_value)
    new_display = _audit_display(new_value)
    if action == "Report Generated":
        # Historical report events stored their HTTP route as the new value.
        # Present the business outcome instead, without mutating immutable logs.
        old_display = "—"
        new_display = "Report generated successfully"
    return {
        "log_id": event.log_code, "performed_by": _safe_audit_text(performed_by) or "System",
        "timestamp": event.occurred_at, "date": event.occurred_at.date(), "time": event.occurred_at.time(),
        "module": _safe_audit_text(event.module) or "General", "action": action,
        "company_name": _audit_company(old_value, new_value), "record_number": _audit_identifier(old_value, new_value),
        "old_value_display": old_display, "new_value_display": new_display,
        "reason_comments": _audit_reason(old_value, new_value), "status": _safe_audit_text(event.status) or "Recorded",
    }


class PermissionUpdate(BaseModel):
    permission_codes: list[str]


class SettingValue(BaseModel):
    category: str
    value: object | None = None
    is_sensitive: bool = False
    confirmation: str | None = None


class LookupPayload(BaseModel):
    category: str
    code: str | None = Field(default=None, max_length=80)
    label: str = Field(min_length=1, max_length=120)
    sort_order: int = 0
    is_active: bool = True


class TemplatePayload(BaseModel):
    template_type: Literal["Email", "Notification", "PDF", "Message"]
    name: str = Field(min_length=1, max_length=120)
    subject: str | None = Field(default=None, max_length=255)
    body: str = Field(min_length=1)
    is_active: bool = True


class TargetPayload(BaseModel):
    period_start: datetime.date
    period_end: datetime.date
    target_amount: float = Field(gt=0)
    sales_executive_id: int | None = None


class ConfirmationPayload(BaseModel):
    confirmation: str


class ApiPaymentPayload(BaseModel):
    invoice_id: int
    amount: Decimal = Field(gt=0)
    payment_method: Literal["Bank Transfer", "UPI", "Credit Card", "Debit Card", "Cheque", "Cash", "Online Payment Gateway"]
    payment_date: datetime.date = Field(default_factory=datetime.date.today)
    reference: str | None = None
    notes: str | None = None


@router.get("/admin/permissions", dependencies=[Depends(require_permission("roles.read"))])
def list_permissions(db: Session = Depends(get_db)):
    items = db.query(Permission).order_by(Permission.module, Permission.action).all()
    return response([{"id": x.id, "code": x.code, "module": x.module, "action": x.action, "description": x.description} for x in items])


@router.get("/admin/roles/access", dependencies=[Depends(require_permission("roles.read"))])
def role_access(db: Session = Depends(get_db)):
    roles = db.query(Role).options(joinedload(Role.parent_role), joinedload(Role.permission_links).joinedload(RolePermission.permission)).order_by(Role.name).all()
    return response([{
        "id": role.id, "name": role.name,
        "parent_role": role.parent_role.name if role.parent_role else None,
        "permissions": sorted(effective_permission_codes(role)),
    } for role in roles])


@router.put("/admin/roles/{role_id}/permissions", dependencies=[Depends(require_permission("roles.update"))])
def update_role_access(role_id: int, payload: PermissionUpdate, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    role = db.query(Role).options(joinedload(Role.permission_links).joinedload(RolePermission.permission)).filter(Role.id == role_id).first()
    if not role:
        raise HTTPException(404, "Role not found")
    if role.name in {"Administrator", "Admin"}:
        raise HTTPException(409, "Administrator override cannot be removed")
    valid = {x.code: x for x in db.query(Permission).filter(Permission.code.in_(payload.permission_codes)).all()}
    unknown = sorted(set(payload.permission_codes) - set(valid))
    if unknown:
        raise HTTPException(422, f"Unknown permissions: {', '.join(unknown)}")
    old = sorted(link.permission.code for link in role.permission_links if link.allowed)
    db.query(RolePermission).filter(RolePermission.role_id == role.id).delete()
    db.add_all([RolePermission(role_id=role.id, permission_id=item.id, allowed=True) for item in valid.values()])
    record_audit(db, module="Roles", action="Permissions updated", user=current_user, request=request, old_value=old, new_value=sorted(valid))
    db.commit()
    return response(sorted(valid), "Role permissions updated")


@router.get("/admin/audit", dependencies=[Depends(require_permission("audit.read"))])
def audit_events(
    user_id: int | None = None, user: str | None = None, module: str | None = None,
    date_from: datetime.date | None = None, date_to: datetime.date | None = None,
    limit: int = Query(100, ge=1, le=1000), db: Session = Depends(get_db),
):
    query = db.query(SystemAuditEvent)
    if user_id: query = query.filter(SystemAuditEvent.user_id == user_id)
    if user:
        term = f"%{user.strip().lower()}%"
        query = query.outerjoin(User, SystemAuditEvent.user_id == User.id).filter(or_(func.lower(SystemAuditEvent.user_email).like(term), func.lower(User.name).like(term)))
    if module: query = query.filter(func.lower(SystemAuditEvent.module) == module.lower())
    if date_from: query = query.filter(SystemAuditEvent.occurred_at >= datetime.datetime.combine(date_from, datetime.time.min))
    if date_to: query = query.filter(SystemAuditEvent.occurred_at < datetime.datetime.combine(date_to + datetime.timedelta(days=1), datetime.time.min))
    rows = query.order_by(SystemAuditEvent.occurred_at.desc()).limit(limit).all()
    names = {item.id: item.name for item in db.query(User).filter(User.id.in_([x.user_id for x in rows if x.user_id])).all()}
    return response([serialize_audit_event(x, names.get(x.user_id)) for x in rows])


@router.delete("/admin/audit/{event_id}", dependencies=[Depends(require_permission("audit.delete"))])
def immutable_audit(event_id: int):
    raise HTTPException(405, "Audit logs are immutable and retained for seven years")


@router.get("/admin/audit-export", dependencies=[Depends(require_role(["Administrator"]))])
def export_audit(user: str | None = None, module: str | None = None, date_from: datetime.date | None = None, date_to: datetime.date | None = None, db: Session = Depends(get_db)):
    stream = StringIO(); writer = csv.writer(stream)
    writer.writerow(["Log ID", "Company Name", "Record No.", "Action", "Previous Information", "Details", "Date", "Time", "Performed By", "Reason / Comments", "Module", "Status"])
    query=db.query(SystemAuditEvent)
    if user:
        term=f"%{user.strip().lower()}%";query=query.outerjoin(User,SystemAuditEvent.user_id==User.id).filter(or_(func.lower(SystemAuditEvent.user_email).like(term),func.lower(User.name).like(term)))
    if module: query=query.filter(func.lower(SystemAuditEvent.module)==module.lower())
    if date_from: query=query.filter(SystemAuditEvent.occurred_at>=datetime.datetime.combine(date_from,datetime.time.min))
    if date_to: query=query.filter(SystemAuditEvent.occurred_at<datetime.datetime.combine(date_to+datetime.timedelta(days=1),datetime.time.min))
    rows = query.order_by(SystemAuditEvent.occurred_at.desc()).all()
    names = {item.id: item.name for item in db.query(User).filter(User.id.in_([x.user_id for x in rows if x.user_id])).all()}
    for x in rows:
        item = serialize_audit_event(x, names.get(x.user_id))
        writer.writerow([item["log_id"], item["company_name"], item["record_number"], item["action"], item["old_value_display"], item["new_value_display"], item["date"], item["time"], item["performed_by"], item["reason_comments"], item["module"], item["status"]])
    return StreamingResponse(iter([stream.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=audit-trail.csv"})


def masked_setting(item: SystemSetting):
    if item.is_sensitive and item.value_json:
        value = "••••••••"
    else:
        try: value = json.loads(item.value_json) if item.value_json is not None else None
        except json.JSONDecodeError: value = item.value_json
    return {"key": item.key, "category": item.category, "value": value, "is_sensitive": item.is_sensitive, "updated_at": item.updated_at}


def setting_value(db: Session, key: str, default=None):
    item = db.query(SystemSetting).filter(SystemSetting.key == key, SystemSetting.is_sensitive.is_(False)).first()
    if not item or item.value_json is None: return default
    try: return json.loads(item.value_json)
    except (json.JSONDecodeError, TypeError): return item.value_json


@router.get("/public/branding")
def public_branding(db: Session = Depends(get_db)):
    logo_url = setting_value(db, "branding.logo_url", None)
    if logo_url and str(logo_url).startswith("/branding-files/"):
        logo_url = f"/api/public/branding/logo/{Path(str(logo_url)).name}"
    return response({"company_name": setting_value(db, "company.name", "Globesctive CRM"),
                     "company_address": setting_value(db, "company.address", ""),
                     "primary_color": setting_value(db, "branding.primary_color", "#2563eb"),
                     "logo_url": logo_url,
                     "enabled_modules": setting_value(db, "modules.enabled", []),
                     "gst_rate": setting_value(db, "tax.gst_rate", 18),
                     "currency": setting_value(db, "finance.currency", "INR"),
                     "timezone": setting_value(db, "regional.timezone", "Asia/Kolkata"),
                     "date_format": setting_value(db, "regional.date_format", "DD/MM/YYYY"),
                     "default_page_size": setting_value(db, "preferences.default_page_size", 25)})


@router.get("/public/branding/logo/{filename}")
def branding_logo(filename: str):
    return file_response("branding_uploads", filename, filename=filename, inline=True)


@router.post("/admin/branding/logo", dependencies=[Depends(require_role(["Administrator"]))])
async def upload_branding_logo(request: Request, logo: UploadFile = File(...), current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    allowed = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/svg+xml": ".svg"}
    if logo.content_type not in allowed: raise HTTPException(415, "Upload a PNG, JPG, WebP or SVG logo")
    content = await logo.read()
    if len(content) > 5 * 1024 * 1024: raise HTTPException(413, "Company logo must be 5 MB or smaller")
    filename = f"company-logo{allowed[logo.content_type]}"
    item = db.query(SystemSetting).filter(SystemSetting.key == "branding.logo_url").first()
    if not item: item = SystemSetting(key="branding.logo_url", category="Logo"); db.add(item)
    old = setting_value(db, "branding.logo_url")
    # Upload first. Never remove the working logo until B2 has accepted its
    # replacement; otherwise a transient provider failure leaves branding
    # broken with no explanation to the administrator.
    write_bytes("branding_uploads", filename, content, logo.content_type)
    value = f"/api/public/branding/logo/{filename}"
    item.value_json = json.dumps(value); item.is_sensitive = False; item.updated_by = current_user.id
    record_audit(db, module="Settings", action="Company logo updated", user=current_user, request=request, old_value=old, new_value=value)
    db.commit()
    old_name = Path(str(old)).name if old else None
    if old_name and old_name != filename:
        try:
            delete_file("branding_uploads", old_name)
        except HTTPException:
            # The new logo and database setting are already safely committed.
            # A stale previous object must not turn a successful upload into a
            # misleading failure; it can be cleaned up on a later attempt.
            pass
    return response({"logo_url": value}, "Company logo updated")


@router.get("/admin/settings", dependencies=[Depends(require_role(["Administrator"]))])
def settings(db: Session = Depends(get_db)):
    return response([masked_setting(x) for x in db.query(SystemSetting).order_by(SystemSetting.category, SystemSetting.key).all()])


@router.put("/admin/settings/{key}", dependencies=[Depends(require_role(["Administrator"]))])
def set_setting(key: str, payload: SettingValue, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    critical = key.startswith(("security.", "backup.", "payment.", "tax.", "modules.", "email.", "whatsapp.", "branding."))
    if key == "audit.retention_years" and int(payload.value or 0) < 7:
        raise HTTPException(422, "Audit logs must be retained for at least seven years")
    if key == "company.name" and db.query(SystemSetting).filter(SystemSetting.key == key).first():
        raise HTTPException(409, "Company name is locked after initial setup")
    if critical and payload.confirmation != "CONFIRM":
        raise HTTPException(422, "Type CONFIRM to change this critical setting")
    if critical:
        backup = BackupRecord(backup_type="Pre-change", status="Running", created_by=current_user.id)
        db.add(backup); db.flush(); backup.backup_code = f"BKP-{backup.id:07d}"
        try: _backup_database(db, backup)
        except Exception as exc:
            db.rollback()
            raise HTTPException(503, f"Critical setting was not changed because the safety backup failed: {exc}")
    item = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    old = masked_setting(item)["value"] if item else None
    if not item:
        item = SystemSetting(key=key, category=payload.category)
        db.add(item)
    item.category = payload.category
    item.is_sensitive = payload.is_sensitive
    item.value_json = encrypt_setting(payload.value) if payload.is_sensitive else json.dumps(payload.value, default=str)
    item.updated_by = current_user.id
    record_audit(db, module="Settings", action=f"Updated {key}", user=current_user, request=request, old_value=old, new_value="[protected]" if payload.is_sensitive else payload.value)
    db.commit(); db.refresh(item)
    return response(masked_setting(item), "Setting saved")


@router.get("/admin/lookups", dependencies=[Depends(require_role(["Administrator"]))])
def lookups(category: str | None = None, db: Session = Depends(get_db)):
    query = db.query(LookupValue)
    if category: query = query.filter(LookupValue.category == category)
    return response([{"id": x.id, "category": x.category, "code": x.code, "label": x.label, "sort_order": x.sort_order, "is_active": x.is_active} for x in query.order_by(LookupValue.category, LookupValue.sort_order, LookupValue.label).all()])


@router.post("/admin/lookups", dependencies=[Depends(require_role(["Administrator"]))])
def create_lookup(payload: LookupPayload, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    base = re.sub(r"[^a-z0-9]+", "-", (payload.code or payload.label).strip().lower()).strip("-") or "value"
    code = base; suffix = 2
    while db.query(LookupValue).filter_by(category=payload.category, code=code).first(): code=f"{base}-{suffix}"; suffix+=1
    item = LookupValue(category=payload.category, code=code, label=payload.label, sort_order=payload.sort_order, is_active=payload.is_active); db.add(item)
    record_audit(db, module="Settings", action="Lookup created", user=current_user, request=request, new_value={**payload.model_dump(), "code": code})
    db.commit(); db.refresh(item)
    return response({"id": item.id}, "Lookup created")


@router.delete("/admin/lookups/{lookup_id}", dependencies=[Depends(require_role(["Administrator"]))])
def delete_lookup(lookup_id: int, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.query(LookupValue).filter_by(id=lookup_id).first()
    if not item: raise HTTPException(404, "Lookup not found")
    old = {"category": item.category, "code": item.code, "label": item.label}
    db.delete(item); record_audit(db, module="Settings", action="Lookup deleted", user=current_user, request=request, old_value=old)
    db.commit(); return response(message="Lookup deleted")


@router.get("/admin/templates", dependencies=[Depends(require_role(["Administrator"]))])
def templates(template_type: str | None = None, db: Session = Depends(get_db)):
    query = db.query(SystemTemplate)
    if template_type: query = query.filter(SystemTemplate.template_type == template_type)
    return response([{"id": x.id, "type": x.template_type, "name": x.name, "subject": x.subject, "body": x.body, "version": x.version, "is_active": x.is_active, "updated_at": x.updated_at} for x in query.order_by(SystemTemplate.template_type, SystemTemplate.name).all()])


@router.post("/admin/templates", dependencies=[Depends(require_role(["Administrator"]))])
def create_template(payload: TemplatePayload, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if db.query(SystemTemplate).filter_by(template_type=payload.template_type, name=payload.name).first(): raise HTTPException(409, "Template name already exists for this type")
    item = SystemTemplate(**payload.model_dump(), updated_by=current_user.id); db.add(item)
    record_audit(db, module="Settings", action="Template created", user=current_user, request=request, new_value={"type": payload.template_type, "name": payload.name})
    db.commit(); db.refresh(item); return response({"id": item.id}, "Template created")


@router.put("/admin/templates/{template_id}", dependencies=[Depends(require_role(["Administrator"]))])
def update_template(template_id: int, payload: TemplatePayload, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.query(SystemTemplate).filter_by(id=template_id).first()
    if not item: raise HTTPException(404, "Template not found")
    old = {"type": item.template_type, "name": item.name, "version": item.version}
    for key, value in payload.model_dump().items(): setattr(item, key, value)
    item.version += 1; item.updated_by = current_user.id
    record_audit(db, module="Settings", action="Template updated", user=current_user, request=request, old_value=old, new_value={"type": item.template_type, "name": item.name, "version": item.version})
    db.commit(); return response({"id": item.id, "version": item.version}, "Template updated")


BACKUP_DIR = Path(os.getenv("BACKUP_DIR", str(data_path("backups")))).expanduser().resolve()
BACKUP_STORAGE = "database_backups"


def _postgres_connection() -> tuple[list[str], dict[str, str]]:
    """Build libpq arguments without exposing the database password in argv."""
    url = make_url(DATABASE_URL)
    args = []
    if url.host: args.extend(("--host", url.host))
    if url.port: args.extend(("--port", str(url.port)))
    if url.username: args.extend(("--username", url.username))
    if url.database: args.extend(("--dbname", url.database))
    env = os.environ.copy()
    if url.password is not None: env["PGPASSWORD"] = url.password
    query = dict(url.query)
    if query.get("sslmode"): env["PGSSLMODE"] = query["sslmode"]
    return args, env


def _run_postgres_tool(command: str, extra_args: list[str]) -> None:
    connection_args, env = _postgres_connection()
    try:
        result = subprocess.run(
            [command, *connection_args, *extra_args], env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(f"{command} is required for PostgreSQL backup operations") from exc
    if result.returncode:
        # libpq errors can contain connection details. Return only the final,
        # bounded line and redact the configured password if it appears.
        detail = result.stderr.decode("utf-8", "replace").strip().splitlines()
        detail = detail[-1] if detail else f"exit code {result.returncode}"
        password = make_url(DATABASE_URL).password
        if password: detail = detail.replace(password, "[redacted]")
        raise RuntimeError(f"{command} failed: {detail[:400]}")


def _backup_bytes(record: BackupRecord) -> tuple[str, bytes]:
    timestamp = f"{datetime.datetime.utcnow():%Y%m%dT%H%M%SZ}"
    if DATABASE_URL.startswith("sqlite"):
        source = Path(DATABASE_URL.removeprefix("sqlite:///"))
        if not source.is_absolute(): source = Path.cwd() / source
        with tempfile.NamedTemporaryFile(suffix=".db") as target:
            with sqlite3.connect(source) as source_db, sqlite3.connect(target.name) as target_db:
                source_db.backup(target_db)
            return f"{record.backup_code}-{timestamp}.db", Path(target.name).read_bytes()
    with tempfile.NamedTemporaryFile(suffix=".dump") as target:
        _run_postgres_tool("pg_dump", ["--format=custom", "--no-owner", "--no-acl", "--file", target.name])
        return f"{record.backup_code}-{timestamp}.dump", Path(target.name).read_bytes()


def _restore_postgres(content: bytes) -> None:
    with tempfile.NamedTemporaryFile(suffix=".dump") as source:
        source.write(content); source.flush()
        _run_postgres_tool("pg_restore", ["--clean", "--if-exists", "--no-owner", "--no-acl", "--single-transaction", "--exit-on-error", source.name])


def _backup_database(db: Session, record: BackupRecord) -> None:
    file_name, content = _backup_bytes(record)
    write_bytes(BACKUP_STORAGE, file_name, content, "application/octet-stream")
    record.file_name = file_name; record.size_bytes = len(content)
    record.checksum = hashlib.sha256(content).hexdigest()
    record.status = "Completed"; record.completed_at = datetime.datetime.utcnow()


def process_automatic_backups(db: Session) -> None:
    now = datetime.datetime.utcnow()
    schedules = (("Daily Incremental", "daily", datetime.timedelta(days=1)), ("Weekly Full", "weekly", datetime.timedelta(days=7)), ("Monthly Archive", "monthly", datetime.timedelta(days=30)))
    enabled = {"daily", "weekly", "monthly"}
    configured = db.query(SystemSetting).filter(SystemSetting.key == "backup.schedule").first()
    if configured and configured.value_json and not configured.is_sensitive:
        try:
            value = json.loads(configured.value_json)
            if isinstance(value, dict):
                enabled = {name for name in enabled if value.get(name, True)}
            elif isinstance(value, str):
                lowered = value.strip().lower()
                if lowered in {"disabled", "off", "none"}: enabled = set()
                elif lowered not in {"default", "automatic", ""}: enabled = {name for name in enabled if name in lowered}
        except (json.JSONDecodeError, TypeError):
            pass
    for backup_type, schedule_name, interval in schedules:
        if schedule_name not in enabled: continue
        last = db.query(BackupRecord).filter(BackupRecord.backup_type == backup_type, BackupRecord.status == "Completed").order_by(BackupRecord.completed_at.desc()).first()
        if last and last.completed_at and now - last.completed_at < interval: continue
        record = BackupRecord(backup_type=backup_type, status="Running")
        db.add(record); db.flush(); record.backup_code = f"BKP-{record.id:07d}"
        try: _backup_database(db, record)
        except Exception as exc:
            record.status = "Failed"; record.error = str(exc); record.completed_at = now
    db.commit()


@router.get("/admin/backups", dependencies=[Depends(require_role(["Administrator"]))])
def backups(db: Session = Depends(get_db)):
    return response([{"id": x.id, "code": x.backup_code, "type": x.backup_type, "status": x.status, "file_name": x.file_name, "location": f"B2:{BACKUP_STORAGE}/{x.file_name}" if x.file_name else None, "size_bytes": x.size_bytes, "checksum": x.checksum, "verified": bool(x.checksum and x.status == "Completed"), "created_at": x.created_at, "completed_at": x.completed_at, "error": x.error} for x in db.query(BackupRecord).order_by(BackupRecord.created_at.desc()).all()])


@router.post("/admin/backups", dependencies=[Depends(require_role(["Administrator"]))])
def create_backup(request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    record = BackupRecord(backup_type="Manual", status="Running", created_by=current_user.id)
    db.add(record); db.flush(); record.backup_code = f"BKP-{record.id:07d}"
    try:
        _backup_database(db, record)
        record_audit(db, module="Backups", action="Backup created", user=current_user, request=request, new_value={"code": record.backup_code, "checksum": record.checksum})
        db.commit()
        return response({"code": record.backup_code, "type": record.backup_type, "file_name": record.file_name, "location": f"B2:{BACKUP_STORAGE}/{record.file_name}", "size_bytes": record.size_bytes, "checksum": record.checksum, "verified": True, "contents": "CRM database, configuration, audit records and transactional data"}, "Backup completed")
    except Exception as exc:
        record.status = "Failed"; record.error = str(exc); record.completed_at = datetime.datetime.utcnow(); db.commit()
        raise HTTPException(500, str(exc))


@router.post("/admin/backups/{backup_id}/restore", dependencies=[Depends(require_role(["Administrator"]))])
def restore_backup(backup_id: int, payload: ConfirmationPayload, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.confirmation != "RESTORE": raise HTTPException(422, "Type RESTORE to confirm database restoration")
    record = db.query(BackupRecord).filter_by(id=backup_id, status="Completed").first()
    if not record or not record.file_name: raise HTTPException(404, "Backup file not found")
    try: content = read_bytes(BACKUP_STORAGE, record.file_name)
    except FileNotFoundError as exc: raise HTTPException(404, "Backup file not found") from exc
    if hashlib.sha256(content).hexdigest() != record.checksum: raise HTTPException(409, "Backup checksum validation failed")
    restored_code = record.backup_code
    safety = BackupRecord(backup_type="Pre-restore", status="Running", created_by=current_user.id)
    db.add(safety); db.flush(); safety.backup_code = f"BKP-{safety.id:07d}"; _backup_database(db, safety); db.commit()
    safety_code = safety.backup_code
    db.close()
    engine.dispose()
    with tempfile.NamedTemporaryFile(suffix=Path(record.file_name).suffix) as source:
        source.write(content); source.flush()
        if DATABASE_URL.startswith("sqlite"):
            destination = Path(DATABASE_URL.removeprefix("sqlite:///"))
            if not destination.is_absolute(): destination = Path.cwd() / destination
            with sqlite3.connect(source.name) as source_db, sqlite3.connect(destination) as target_db:
                source_db.backup(target_db)
        else: _restore_postgres(content)
    verification = SessionLocal()
    try:
        record_audit(verification, module="Backups", action="Backup restored", user=verification.query(User).filter_by(id=current_user.id).first(), request=request, new_value={"backup": restored_code, "safety_backup": safety_code})
        verification.commit()
    finally: verification.close()
    return response({"restored": restored_code, "safety_backup": safety_code}, "Backup restored. Restart backend workers before continuing.")


@router.get("/admin/system-health", dependencies=[Depends(require_role(["Administrator"]))])
def system_health(db: Session = Depends(get_db)):
    database_ok = True
    try: db.execute(func.current_timestamp().select())
    except Exception: database_ok = False
    last_backup = db.query(BackupRecord).filter(BackupRecord.status == "Completed").order_by(BackupRecord.completed_at.desc()).first()
    return response({"api": "Healthy", "database": "Healthy" if database_ok else "Unavailable", "database_driver": engine.url.drivername,
                     "backup_mode": "Application (B2)",
                     "manual_backup_supported": True,
                     "last_backup": last_backup.completed_at if last_backup else None, "time": datetime.datetime.utcnow()})


def period_bounds(date_from, date_to):
    today = datetime.date.today()
    end = date_to or today
    start = date_from or end.replace(day=1)
    if end < start: raise HTTPException(422, "End date must be on or after start date")
    return start, end


@router.get("/dashboard/kpis", dependencies=[Depends(require_permission("dashboard.read"))])
def kpis(
    date_from: datetime.date | None = None, date_to: datetime.date | None = None,
    exhibition_id: int | None = None, sales_executive_id: int | None = None,
    client_id: int | None = None, country: str | None = None, department: str | None = None,
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    start, end = period_bounds(date_from, date_to)
    start_dt = datetime.datetime.combine(start, datetime.time.min)
    end_dt = datetime.datetime.combine(end + datetime.timedelta(days=1), datetime.time.min)
    prior_end = start - datetime.timedelta(days=1)
    prior_start = prior_end - (end - start)
    role = current_user.role.name
    if role == "Finance Team":
        exhibition_id = sales_executive_id = client_id = None
        country = department = None
    elif role == "Design Team":
        sales_executive_id = client_id = None
        country = department = None
    elif role == "Sales Executive":
        sales_executive_id = current_user.id
        department = None
    sales_team_ids = [row.id for row in db.query(User).join(Role).filter(Role.name == "Sales Executive", User.is_active.is_(True)).all()]
    if role == "Sales Executive":
        executive_scope_ids = [current_user.id]
    elif role == "Sales Manager":
        executive_scope_ids = [sales_executive_id] if sales_executive_id and sales_executive_id in sales_team_ids else sales_team_ids
    elif sales_executive_id:
        executive_scope_ids = [sales_executive_id]
    else:
        executive_scope_ids = None
    department_user_ids = [x.id for x in db.query(User).filter(User.department == department).all()] if department else None

    def apply_invoice_scope(q):
        q = q.outerjoin(ClientQuotation, Invoice.quotation_id == ClientQuotation.id).outerjoin(BoothBooking, Invoice.booth_booking_id == BoothBooking.id)
        scope_ids = executive_scope_ids if executive_scope_ids is not None else department_user_ids
        if scope_ids is not None:
            if not scope_ids:
                return q.filter(False)
            q = q.filter(or_(
                Client.assigned_to.in_(scope_ids),
                ClientQuotation.sales_executive_id.in_(scope_ids),
                BoothBooking.sales_executive_id.in_(scope_ids),
            ))
        return q

    def invoice_query(s, e):
        q = db.query(Invoice).join(Client, Invoice.client_id == Client.id).filter(Invoice.issued_at >= s, Invoice.issued_at < e, Invoice.status != "Cancelled")
        q = apply_invoice_scope(q)
        if client_id: q = q.filter(Invoice.client_id == client_id)
        if country: q = q.filter(func.lower(func.trim(Client.country)) == country.strip().lower())
        if exhibition_id:
            exhibition = db.query(Exhibition).filter_by(id=exhibition_id).first()
            q = q.filter(Invoice.exhibition == (exhibition.name if exhibition else "__none__"))
        return q

    invoices = invoice_query(start_dt, end_dt).all()
    prior = invoice_query(datetime.datetime.combine(prior_start, datetime.time.min), datetime.datetime.combine(prior_end + datetime.timedelta(days=1), datetime.time.min)).all()
    revenue = sum(float(x.paid_amount or 0) for x in invoices)
    prior_revenue = sum(float(x.paid_amount or 0) for x in prior)
    total_sales = sum(1 for x in invoices if x.status in {"Paid", "Partially Paid", "Sent", "Generated"})

    # Lead and customer stock KPIs deliberately represent the current CRM
    # inventory. Date filters continue to apply to period sales, payments and
    # tasks, but must not make "Total leads/clients" disagree with their lists.
    leads = db.query(Lead).filter(Lead.is_archived.is_(False))
    record_scope_ids = executive_scope_ids if executive_scope_ids is not None else department_user_ids
    if record_scope_ids is not None:
        leads = leads.filter(Lead.assigned_to.in_(record_scope_ids)) if record_scope_ids else leads.filter(False)
    if country: leads = leads.filter(func.lower(func.trim(Lead.country)) == country.strip().lower())
    lead_rows = leads.all(); converted = sum(x.status == "Converted" for x in lead_rows); lost = sum(x.status == "Lost" for x in lead_rows)

    clients = db.query(Client).filter(Client.is_archived.is_(False))
    if record_scope_ids is not None:
        clients = clients.filter(Client.assigned_to.in_(record_scope_ids)) if record_scope_ids else clients.filter(False)
    if country: clients = clients.filter(func.lower(func.trim(Client.country)) == country.strip().lower())
    client_rows = clients.all()

    booths = db.query(Booth).filter(Booth.is_archived.is_(False))
    if record_scope_ids is not None:
        booths = booths.filter(Booth.sales_executive_id.in_(record_scope_ids)) if record_scope_ids else booths.filter(False)
    if exhibition_id: booths = booths.filter(Booth.exhibition_id == exhibition_id)
    booth_rows = booths.all(); occupied_states = {"Reserved", "Booked", "Payment Pending", "Confirmed", "Occupied", "Completed"}
    exhibitions_query = db.query(Exhibition).filter(Exhibition.is_archived.is_(False))
    if record_scope_ids is not None:
        exhibition_ids = {row.exhibition_id for row in booth_rows}
        exhibitions_query = exhibitions_query.filter(Exhibition.id.in_(exhibition_ids)) if exhibition_ids else exhibitions_query.filter(False)
    exhibitions = exhibitions_query.all()

    payment_query = db.query(InvoicePayment).join(Invoice, InvoicePayment.invoice_id == Invoice.id).join(Client, Invoice.client_id == Client.id)
    payment_query = apply_invoice_scope(payment_query).filter(InvoicePayment.received_at >= start_dt, InvoicePayment.received_at < end_dt, InvoicePayment.status == "Paid")
    payments = payment_query.all()
    outstanding = sum(max(float(x.amount or 0) - float(x.paid_amount or 0), 0) for x in invoices)
    overdue = sum(max(float(x.amount or 0) - float(x.paid_amount or 0), 0) for x in invoices if (x.due_date and x.due_date < datetime.date.today()))
    gst = sum(float(x.gst_amount or 0) for x in invoices)

    tasks = db.query(SalesTask).filter(SalesTask.due_at >= start_dt, SalesTask.due_at < end_dt)
    if record_scope_ids is not None:
        tasks = tasks.filter(SalesTask.assigned_to.in_(record_scope_ids)) if record_scope_ids else tasks.filter(False)
    task_rows = tasks.all(); completed_tasks = [x for x in task_rows if x.status == "Completed"]
    target_q = db.query(SalesTarget).filter(SalesTarget.period_start <= end, SalesTarget.period_end >= start)
    if executive_scope_ids is not None:
        target_q = target_q.filter(or_(SalesTarget.sales_executive_id.in_(executive_scope_ids), SalesTarget.sales_executive_id.is_(None))) if executive_scope_ids else target_q.filter(False)
    target = sum(float(x.target_amount) for x in target_q.all())

    all_groups = {
        "period": {"from": start, "to": end, "refreshed_at": datetime.datetime.utcnow(), "refresh_seconds": 300},
        "sales": {"total_revenue": revenue, "period_sales": total_sales, "average_deal_value": revenue / total_sales if total_sales else 0, "sales_conversion_rate": round(converted / len(lead_rows) * 100, 2) if lead_rows else 0, "target_achievement": round(revenue / target * 100, 2) if target else None, "sales_growth": round((revenue - prior_revenue) / prior_revenue * 100, 2) if prior_revenue else None},
        "leads": {"total": len(lead_rows), "qualified": sum(x.status in {"Brief", "Design Request", "Design Approved", "Negotiation", "Won", "Converted"} for x in lead_rows), "lost": lost, "converted": converted, "average_response_time_hours": None, "average_conversion_time_days": None},
        "customers": {"total": len(client_rows), "active": sum(x.status == "Active" for x in client_rows), "repeat": sum(bool(x.is_repeat_customer) for x in client_rows), "retention_rate": round(sum(x.status == "Active" for x in client_rows) / len(client_rows) * 100, 2) if client_rows else 0, "satisfaction_score": None},
        "exhibitions": {"total": len(exhibitions), "active": sum(x.status == "Ongoing" for x in exhibitions), "upcoming": sum(x.status == "Upcoming" for x in exhibitions), "total_booths": len(booth_rows), "occupancy_rate": round(sum(x.booking_status in occupied_states for x in booth_rows) / len(booth_rows) * 100, 2) if booth_rows else 0, "booth_revenue": sum(float(x.final_price or 0) for x in booth_rows if x.booking_status in occupied_states)},
        "finance": {"outstanding_payments": outstanding, "payments_received": sum(float(x.amount or 0) for x in payments), "overdue_payments": overdue, "gst_collected": gst, "profit_margin": None},
        "operations": {"completed_tasks": len(completed_tasks), "pending_tasks": sum(x.status != "Completed" for x in task_rows), "employee_productivity": round(len(completed_tasks) / len(task_rows) * 100, 2) if task_rows else 0, "average_follow_up_time_hours": None, "average_resolution_time_hours": None},
        "data_notes": {"profit_margin": "Not calculated because the SRS data model has no expense/cost ledger", "satisfaction_score": "Not calculated because no customer survey source is defined", "response_metrics": "Available after workflow timestamps are recorded consistently"},
    }

    if role in {"Sales Executive", "Sales Manager", "Managing Director", "Administrator"}:
        executive_query = db.query(User).join(Role).filter(Role.name == "Sales Executive", User.is_active.is_(True))
        # Use the exact executive/department scope already applied to the KPI
        # groups above. This keeps table totals aligned when a manager,
        # director, or administrator changes an existing dashboard filter.
        if record_scope_ids is not None:
            executive_query = executive_query.filter(User.id.in_(record_scope_ids)) if record_scope_ids else executive_query.filter(False)
        performance = []
        qualified_statuses = {"Brief", "Design Request", "Design Approved", "Negotiation", "Won", "Converted"}
        sale_statuses = {"Paid", "Partially Paid", "Sent", "Generated"}
        today_start = datetime.datetime.combine(datetime.date.today(), datetime.time.min)
        today_end = today_start + datetime.timedelta(days=1)
        now = datetime.datetime.now()
        for executive in executive_query.order_by(User.name).all():
            executive_leads = db.query(Lead).filter(Lead.assigned_to == executive.id, Lead.is_archived.is_(False))
            if country:
                executive_leads = executive_leads.filter(func.lower(func.trim(Lead.country)) == country.strip().lower())
            executive_lead_rows = executive_leads.all()
            executive_invoices = (db.query(Invoice).join(Client, Invoice.client_id == Client.id)
                .outerjoin(ClientQuotation, Invoice.quotation_id == ClientQuotation.id)
                .outerjoin(BoothBooking, Invoice.booth_booking_id == BoothBooking.id)
                .filter(Invoice.issued_at >= start_dt, Invoice.issued_at < end_dt, Invoice.status != "Cancelled")
                .filter(or_(Client.assigned_to == executive.id,
                            ClientQuotation.sales_executive_id == executive.id,
                            BoothBooking.sales_executive_id == executive.id)))
            if client_id:
                executive_invoices = executive_invoices.filter(Invoice.client_id == client_id)
            if country:
                executive_invoices = executive_invoices.filter(func.lower(func.trim(Client.country)) == country.strip().lower())
            if exhibition_id:
                selected_exhibition = db.query(Exhibition).filter_by(id=exhibition_id).first()
                executive_invoices = executive_invoices.filter(Invoice.exhibition == (selected_exhibition.name if selected_exhibition else "__none__"))
            executive_invoice_rows = executive_invoices.all()
            today_sales_query = (db.query(Invoice).join(Client, Invoice.client_id == Client.id)
                .outerjoin(ClientQuotation, Invoice.quotation_id == ClientQuotation.id)
                .outerjoin(BoothBooking, Invoice.booth_booking_id == BoothBooking.id)
                .filter(Invoice.issued_at >= today_start, Invoice.issued_at < today_end,
                        Invoice.status.in_(sale_statuses), Invoice.status != "Cancelled")
                .filter(or_(Client.assigned_to == executive.id,
                            ClientQuotation.sales_executive_id == executive.id,
                            BoothBooking.sales_executive_id == executive.id)))
            if client_id:
                today_sales_query = today_sales_query.filter(Invoice.client_id == client_id)
            if country:
                today_sales_query = today_sales_query.filter(func.lower(func.trim(Client.country)) == country.strip().lower())
            if exhibition_id:
                selected_exhibition = db.query(Exhibition).filter_by(id=exhibition_id).first()
                today_sales_query = today_sales_query.filter(Invoice.exhibition == (selected_exhibition.name if selected_exhibition else "__none__"))
            today_sales = today_sales_query.count()
            followups = (db.query(LeadFollowUp).join(Lead, LeadFollowUp.lead_id == Lead.id)
                         .filter(LeadFollowUp.executive_id == executive.id, LeadFollowUp.is_completed.is_(False),
                                 Lead.is_archived.is_(False)))
            lead_count = len(executive_lead_rows)
            converted_count = sum(item.status == "Converted" for item in executive_lead_rows)
            performance.append({
                "user_id": executive.id, "name": executive.name, "leads": lead_count,
                "qualified": sum(item.status in qualified_statuses for item in executive_lead_rows),
                "converted": converted_count, "lost": sum(item.status == "Lost" for item in executive_lead_rows),
                "revenue": sum(float(item.paid_amount or 0) for item in executive_invoice_rows),
                "period_sales": sum(item.status in sale_statuses for item in executive_invoice_rows),
                "conversion_rate": round(converted_count / lead_count * 100, 2) if lead_count else 0,
                "sales_today": today_sales,
                "overdue_followups": followups.filter(LeadFollowUp.due_at < now).count(),
                "pending_followups": followups.filter(LeadFollowUp.due_at >= now).count(),
            })
        all_groups["executive_performance"] = performance

    design_query = db.query(DesignRequest)
    if role == "Design Team":
        design_query = design_query.filter(or_(DesignRequest.assigned_designer_id == current_user.id, DesignRequest.assigned_designer_id.is_(None)))
    if exhibition_id:
        design_query = design_query.filter(DesignRequest.exhibition_id == exhibition_id)
    design_rows = design_query.all()
    today = datetime.date.today()
    design_tasks = db.query(DesignTask)
    if role == "Design Team":
        design_tasks = design_tasks.filter(DesignTask.assigned_to == current_user.id)
    design_task_rows = design_tasks.all()
    all_groups["design"] = {
        "total_requests": len(design_rows),
        "new_requests": sum(x.status == "New Request" for x in design_rows),
        "in_progress_requests": sum(x.status in {"Brief Received", "Assigned", "Concept Design", "Internal Review"} for x in design_rows),
        "client_review_requests": sum(x.status == "Client Review" for x in design_rows),
        "revision_requests": sum(x.status == "Revision" for x in design_rows),
        "approved_requests": sum(bool(x.approved_at) for x in design_rows),
        "overdue_requests": sum(bool(x.required_delivery_date and x.required_delivery_date < today and not x.approved_at) for x in design_rows),
        "due_today_requests": sum(x.required_delivery_date == today and not x.approved_at for x in design_rows),
        "completed_design_tasks": sum(x.status == "Completed" for x in design_task_rows),
        "pending_design_tasks": sum(x.status != "Completed" for x in design_task_rows),
    }

    user_names = {row.id: row.name for row in db.query(User).all()}
    breakdowns = {}
    if "performance" in locals():
        breakdowns["sales"] = {
            "title": "Sales breakdown by executive",
            "columns": [
                {"key": "name", "label": "Sales Executive", "format": "text"},
                {"key": "revenue", "label": "Revenue", "format": "currency"},
                {"key": "sales", "label": "Sales", "format": "number"},
                {"key": "average_deal", "label": "Average Deal", "format": "currency"},
                {"key": "conversion_rate", "label": "Conversion Rate", "format": "percent"},
            ],
            "rows": [{
                "key": row["user_id"], "name": row["name"], "revenue": row["revenue"],
                "sales": row["period_sales"],
                "average_deal": row["revenue"] / row["period_sales"] if row["period_sales"] else 0,
                "conversion_rate": row["conversion_rate"],
            } for row in performance],
        }
        breakdowns["leads"] = {
            "title": "Lead breakdown by executive",
            "columns": [
                {"key": "name", "label": "Sales Executive", "format": "text"},
                {"key": "leads", "label": "Leads", "format": "number"},
                {"key": "qualified", "label": "Qualified", "format": "number"},
                {"key": "converted", "label": "Converted", "format": "number"},
                {"key": "lost", "label": "Lost", "format": "number"},
                {"key": "conversion_rate", "label": "Conversion Rate", "format": "percent"},
            ],
            "rows": [{key: value for key, value in row.items() if key not in {"revenue", "period_sales", "sales_today", "overdue_followups", "pending_followups"}} for row in performance],
        }

    customer_groups = {}
    for row in client_rows:
        key = row.assigned_to
        item = customer_groups.setdefault(key, {"key": key or "unassigned", "name": user_names.get(key, "Unassigned"), "customers": 0, "active": 0, "repeat": 0})
        item["customers"] += 1; item["active"] += row.status == "Active"; item["repeat"] += bool(row.is_repeat_customer)
    for item in customer_groups.values():
        item["retention_rate"] = round(item["active"] / item["customers"] * 100, 2) if item["customers"] else 0
    breakdowns["customers"] = {"title": "Customer breakdown by executive", "columns": [
        {"key": "name", "label": "Sales Executive", "format": "text"}, {"key": "customers", "label": "Customers", "format": "number"},
        {"key": "active", "label": "Active", "format": "number"}, {"key": "repeat", "label": "Repeat", "format": "number"},
        {"key": "retention_rate", "label": "Retention Rate", "format": "percent"}], "rows": list(customer_groups.values())}

    exhibition_rows = []
    for item in exhibitions:
        item_booths = [row for row in booth_rows if row.exhibition_id == item.id]
        occupied_count = sum(row.booking_status in occupied_states for row in item_booths)
        exhibition_rows.append({"key": item.id, "name": item.name, "status": item.status, "booths": len(item_booths),
                                "occupied": occupied_count, "occupancy_rate": round(occupied_count / len(item_booths) * 100, 2) if item_booths else 0,
                                "revenue": sum(float(row.final_price or 0) for row in item_booths if row.booking_status in occupied_states)})
    breakdowns["exhibitions"] = {"title": "Exhibition breakdown", "columns": [
        {"key": "name", "label": "Exhibition", "format": "text"}, {"key": "status", "label": "Status", "format": "status"},
        {"key": "booths", "label": "Booths", "format": "number"}, {"key": "occupied", "label": "Occupied", "format": "number"},
        {"key": "occupancy_rate", "label": "Occupancy", "format": "percent"}, {"key": "revenue", "label": "Booth Revenue", "format": "currency"}], "rows": exhibition_rows}

    payment_by_invoice = {}
    for item in payments: payment_by_invoice[item.invoice_id] = payment_by_invoice.get(item.invoice_id, 0) + float(item.amount or 0)
    finance_groups = {}
    for item in invoices:
        status = item.status or "Unknown"
        row = finance_groups.setdefault(status, {"key": status, "status": status, "invoices": 0, "outstanding": 0, "received": 0, "overdue": 0, "gst": 0})
        balance = max(float(item.amount or 0) - float(item.paid_amount or 0), 0)
        row["invoices"] += 1; row["outstanding"] += balance; row["received"] += payment_by_invoice.get(item.id, 0); row["gst"] += float(item.gst_amount or 0)
        if item.due_date and item.due_date < today: row["overdue"] += balance
    breakdowns["finance"] = {"title": "Financial breakdown by invoice status", "columns": [
        {"key": "status", "label": "Invoice Status", "format": "status"}, {"key": "invoices", "label": "Invoices", "format": "number"},
        {"key": "outstanding", "label": "Outstanding", "format": "currency"}, {"key": "received", "label": "Payments Received", "format": "currency"},
        {"key": "overdue", "label": "Overdue", "format": "currency"}, {"key": "gst", "label": "GST", "format": "currency"}], "rows": list(finance_groups.values())}

    operation_groups = {}
    for item in task_rows:
        key = item.assigned_to
        row = operation_groups.setdefault(key, {"key": key or "unassigned", "name": user_names.get(key, "Unassigned"), "tasks": 0, "completed": 0, "pending": 0})
        row["tasks"] += 1; row["completed"] += item.status == "Completed"; row["pending"] += item.status != "Completed"
    for row in operation_groups.values(): row["productivity"] = round(row["completed"] / row["tasks"] * 100, 2) if row["tasks"] else 0
    breakdowns["operations"] = {"title": "Operational breakdown by assignee", "columns": [
        {"key": "name", "label": "Assignee", "format": "text"}, {"key": "tasks", "label": "Tasks", "format": "number"},
        {"key": "completed", "label": "Completed", "format": "number"}, {"key": "pending", "label": "Pending", "format": "number"},
        {"key": "productivity", "label": "Productivity", "format": "percent"}], "rows": list(operation_groups.values())}

    design_groups = {}
    for item in design_rows:
        key = item.assigned_designer_id
        row = design_groups.setdefault(key, {"key": key or "unassigned", "name": user_names.get(key, "Unassigned"), "requests": 0, "new": 0, "in_progress": 0, "review": 0, "revisions": 0, "approved": 0, "overdue": 0, "completed_tasks": 0, "pending_tasks": 0})
        row["requests"] += 1; row["new"] += item.status == "New Request"; row["in_progress"] += item.status in {"Brief Received", "Assigned", "Concept Design", "Internal Review"}
        row["review"] += item.status == "Client Review"; row["revisions"] += item.status == "Revision"; row["approved"] += bool(item.approved_at)
        row["overdue"] += bool(item.required_delivery_date and item.required_delivery_date < today and not item.approved_at)
    for item in design_task_rows:
        key = item.assigned_to
        row = design_groups.setdefault(key, {"key": key or "unassigned", "name": user_names.get(key, "Unassigned"), "requests": 0, "new": 0, "in_progress": 0, "review": 0, "revisions": 0, "approved": 0, "overdue": 0, "completed_tasks": 0, "pending_tasks": 0})
        row["completed_tasks"] += item.status == "Completed"; row["pending_tasks"] += item.status != "Completed"
    breakdowns["design"] = {"title": "Design workflow breakdown by designer", "columns": [
        {"key": "name", "label": "Designer", "format": "text"}, {"key": "requests", "label": "Requests", "format": "number"},
        {"key": "new", "label": "New", "format": "number"}, {"key": "in_progress", "label": "In Progress", "format": "number"},
        {"key": "review", "label": "Client Review", "format": "number"}, {"key": "revisions", "label": "Revisions", "format": "number"},
        {"key": "approved", "label": "Approved", "format": "number"}, {"key": "overdue", "label": "Overdue", "format": "number"},
        {"key": "completed_tasks", "label": "Completed Tasks", "format": "number"}, {"key": "pending_tasks", "label": "Pending Tasks", "format": "number"}], "rows": list(design_groups.values())}

    visible_by_role = {
        "Finance Team": ("finance",),
        "Design Team": ("design",),
        "Sales Executive": ("sales", "leads", "customers", "exhibitions", "operations"),
        "Sales Manager": ("sales", "leads", "customers", "exhibitions", "finance", "operations"),
        "Managing Director": ("sales", "leads", "customers", "exhibitions", "finance", "operations", "design"),
        "Administrator": ("sales", "leads", "customers", "exhibitions", "finance", "operations", "design"),
    }
    visible = visible_by_role.get(role, ())
    scoped = {"period": all_groups["period"], "visible_groups": list(visible)}
    scoped.update({key: all_groups[key] for key in visible})
    scoped["breakdowns"] = {key: breakdowns[key] for key in visible if key in breakdowns}
    relevant_notes = {}
    if any(key in visible for key in ("sales", "leads")):
        relevant_notes["response_metrics"] = all_groups["data_notes"]["response_metrics"]
    if "customers" in visible:
        relevant_notes["satisfaction_score"] = all_groups["data_notes"]["satisfaction_score"]
    if "finance" in visible:
        relevant_notes["profit_margin"] = all_groups["data_notes"]["profit_margin"]
    if relevant_notes:
        scoped["data_notes"] = relevant_notes
    return response(scoped)


@router.get("/dashboard/kpi-options", dependencies=[Depends(require_permission("dashboard.read"))])
def kpi_options(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    role = current_user.role.name
    executives = db.query(User).join(Role).filter(Role.name == "Sales Executive", User.is_active.is_(True)).order_by(User.name).all()
    clients = db.query(Client).filter(Client.is_archived.is_(False)).order_by(Client.company_name).all()
    if role == "Sales Executive":
        clients = [x for x in clients if x.assigned_to == current_user.id]
    elif role == "Sales Manager":
        team_ids = {x.id for x in executives}
        clients = [x for x in clients if x.assigned_to in team_ids]
    exhibitions = db.query(Exhibition).filter(Exhibition.is_archived.is_(False)).order_by(Exhibition.name).all()
    available_filters = {
        "Finance Team": [],
        "Design Team": [],
        "Sales Executive": ["exhibition_id", "client_id", "country"],
        "Sales Manager": ["exhibition_id", "sales_executive_id", "department", "client_id", "country"],
        "Managing Director": ["exhibition_id", "sales_executive_id", "department", "client_id", "country"],
        "Administrator": ["exhibition_id", "sales_executive_id", "department", "client_id", "country"],
    }.get(role, [])
    return response({
        "available_filters": available_filters,
        "exhibitions": [{"id": x.id, "name": x.name} for x in exhibitions] if "exhibition_id" in available_filters else [],
        "sales_executives": [{"id": x.id, "name": x.name} for x in executives] if "sales_executive_id" in available_filters else [],
        "clients": [{"id": x.id, "name": x.company_name} for x in clients] if "client_id" in available_filters else [],
        "departments": [x for (x,) in db.query(User.department).filter(User.department.isnot(None)).distinct().order_by(User.department).all()] if "department" in available_filters else [],
        "countries": sorted({x.country for x in clients if x.country}) if "country" in available_filters else [],
    })


@router.post("/dashboard/sales-targets", dependencies=[Depends(require_permission("dashboard.update"))])
def create_target(payload: TargetPayload, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.period_end < payload.period_start: raise HTTPException(422, "Target end date must be after start date")
    item = SalesTarget(**payload.model_dump(), created_by=current_user.id); db.add(item)
    record_audit(db, module="Dashboard", action="Sales target created", user=current_user, request=request, new_value=payload.model_dump())
    db.commit(); db.refresh(item)
    return response({"id": item.id}, "Sales target created")


# Module 18 compatibility endpoints. Module 9 remains the source of truth; these
# endpoints expose payments as their own REST resource without duplicating logic.
@router.get("/payments", dependencies=[Depends(require_permission("payments.read"))])
def api_payments(invoice_id: int | None = None, db: Session = Depends(get_db)):
    query = db.query(InvoicePayment)
    if invoice_id: query = query.filter(InvoicePayment.invoice_id == invoice_id)
    return response([{"id": x.id, "invoice_id": x.invoice_id, "receipt_number": x.receipt_number, "amount": float(x.amount), "method": x.payment_method, "status": x.status, "received_at": x.received_at} for x in query.order_by(InvoicePayment.received_at.desc()).all()])


@router.post("/payments", dependencies=[Depends(require_permission("payments.create"))])
def api_record_payment(payload: ApiPaymentPayload, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.payment_date > datetime.date.today(): raise HTTPException(422, "Payment date cannot be in the future")
    invoice = db.query(Invoice).filter_by(id=payload.invoice_id).first()
    if not invoice: raise HTTPException(404, "Invoice not found")
    from app.routers.invoices import PaymentPayload, record_payment
    result = record_payment(invoice.id, PaymentPayload(amount=payload.amount, payment_method=payload.payment_method, reference=payload.reference, notes=payload.notes), current_user, db)
    return response(result, "Payment recorded and receipt generated")
