import json
import os
from app import email_transport as smtplib
from datetime import date, datetime, timedelta
from email.message import EmailMessage

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import (Exhibition, Invoice, Notification, NotificationDeliveryAttempt,
                        NotificationPreference, SalesTask, User)
from app.settings_service import get_plain_setting, smtp_settings

router = APIRouter(prefix="/api/notifications", tags=["Notification Center"])
TYPES = ["New Lead Assigned", "Task Reminder", "Meeting Reminder", "Payment Due", "Approval Required", "Quotation Approved",
         "Booking Confirmed", "Exhibition Reminder", "System Alert"]


class PreferencePayload(BaseModel):
    in_app_enabled: bool = True
    email_enabled: bool = False
    sms_enabled: bool = False
    enabled_types: list[str] = Field(default_factory=lambda: TYPES.copy())
    reminder_lead_minutes: int = Field(default=30, ge=0, le=10080)


def preference(db, user_id):
    row = db.query(NotificationPreference).filter_by(user_id=user_id).first()
    if not row:
        row = NotificationPreference(user_id=user_id, enabled_types=json.dumps(TYPES)); db.add(row); db.flush()
    return row


def enabled(row, notification_type):
    if notification_type == "Approval Required":
        return True
    try: values = json.loads(row.enabled_types) if row.enabled_types else TYPES
    except json.JSONDecodeError: values = TYPES
    return notification_type in values


def send_email(db, user, notification):
    config = smtp_settings(db); host = config["host"]; sender = config["sender"]
    if not host or not sender or not user.email: raise RuntimeError("SMTP is not configured")
    message = EmailMessage(); message["From"] = sender; message["To"] = user.email; message["Subject"] = notification.title
    message.set_content(f"{notification.message}\n\nOpen Globesctive CRM to view the related record.")
    use_ssl = config["use_ssl"]
    client = smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    with client(host, config["port"], timeout=20) as server:
        if not use_ssl and config["use_tls"]: server.starttls()
        if config["username"]: server.login(config["username"], config["password"] or "")
        server.send_message(message)


def create_notification(db, recipient_id, notification_type, title, message, related_module=None, related_record_id=None,
                        action_url=None, idempotency_key=None, deliver_email=False):
    """Create an in-app notification.

    Email is deliberately opt-in. Business actions that communicate with a client
    (design review, quotation, invoice, password reset, and communications) use
    their explicit mail senders instead of turning every internal alert into mail.
    """
    if not recipient_id: return None
    if notification_type not in TYPES: raise ValueError(f"Unsupported notification type: {notification_type}")
    if idempotency_key:
        existing = db.query(Notification).filter_by(idempotency_key=idempotency_key).first()
        if existing: return existing
    pref = preference(db, recipient_id)
    rules=get_plain_setting(db,"notifications.rules",{}) or {}
    event_keys={"Task Reminder":"task_reminders","Meeting Reminder":"task_reminders","Payment Due":"payment_due","Booking Confirmed":"booking_confirmed"}
    if event_keys.get(notification_type) and rules.get(event_keys[notification_type],True) is False:return None
    if rules.get("in_app",True) is False and notification_type!="Approval Required":return None
    if not enabled(pref, notification_type): return None
    row = Notification(notification_type=notification_type, title=title, message=message, recipient_id=recipient_id,
                       related_module=related_module, related_record_id=related_record_id, action_url=action_url,
                       idempotency_key=idempotency_key)
    db.add(row); db.flush(); row.notification_code = f"NOTIF-{row.id:06d}"
    if deliver_email and pref.email_enabled and rules.get("email",True):
        db.add(NotificationDeliveryAttempt(notification_id=row.id, channel="Email", status="Pending"))
    return row


def notify_managers(db, company_name, action, related_module=None, related_record_id=None, action_url=None, key=None):
    """Notify every active Sales Manager when an action enters an approval queue."""
    managers = db.query(User).filter(User.is_active.is_(True), User.role.has(name="Sales Manager")).all()
    for manager in managers:
        create_notification(db, manager.id, "Approval Required",
                            f"Approval required for {company_name} – {action}",
                            f"{company_name} requires manager approval for {action.lower()}.",
                            related_module, related_record_id, action_url,
                            f"{key}:manager:{manager.id}" if key else None)


def serialize(row):
    return {"id": row.id, "notification_id": row.notification_code, "type": row.notification_type, "title": row.title,
            "message": row.message, "related_module": row.related_module, "related_record_id": row.related_record_id,
            "action_url": row.action_url, "is_read": row.is_read, "read_at": row.read_at, "created_at": row.created_at}


@router.get("")
def list_notifications(unread_only: bool = False, notification_type: str | None = None, limit: int = Query(50, ge=1, le=200),
                       user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    pref = preference(db, user.id)
    if not pref.in_app_enabled:
        db.commit(); return {"unread_count": 0, "items": []}
    query = db.query(Notification).filter_by(recipient_id=user.id)
    if unread_only: query = query.filter(Notification.is_read.is_(False))
    if notification_type: query = query.filter(Notification.notification_type == notification_type)
    rows = query.order_by(Notification.created_at.desc()).limit(limit).all()
    unread = db.query(Notification).filter_by(recipient_id=user.id, is_read=False).count()
    return {"unread_count": unread, "items": [serialize(x) for x in rows]}


@router.post("/{notification_id}/read")
def mark_read(notification_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.query(Notification).filter_by(id=notification_id, recipient_id=user.id).first()
    if not row: raise HTTPException(status_code=404, detail="Notification not found")
    row.is_read = True; row.read_at = datetime.utcnow(); db.commit(); return serialize(row)


@router.post("/read-all")
def read_all(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.query(Notification).filter_by(recipient_id=user.id, is_read=False).update({Notification.is_read: True, Notification.read_at: datetime.utcnow()})
    db.commit(); return {"message": "All notifications marked as read"}


@router.get("/preferences")
def get_preferences(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = preference(db, user.id); db.commit()
    try: selected = json.loads(row.enabled_types) if row.enabled_types else TYPES
    except json.JSONDecodeError: selected = TYPES
    return {"types": TYPES, "in_app_enabled": row.in_app_enabled, "email_enabled": row.email_enabled,
            "sms_enabled": row.sms_enabled, "sms_available": False, "enabled_types": selected,
            "reminder_lead_minutes": row.reminder_lead_minutes}


@router.put("/preferences")
def save_preferences(payload: PreferencePayload, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    invalid = set(payload.enabled_types) - set(TYPES)
    if invalid: raise HTTPException(status_code=422, detail="Invalid notification type")
    if payload.sms_enabled: raise HTTPException(status_code=422, detail="SMS delivery is not configured")
    row = preference(db, user.id); row.in_app_enabled = payload.in_app_enabled; row.email_enabled = payload.email_enabled
    row.sms_enabled = False; row.enabled_types = json.dumps(payload.enabled_types); row.reminder_lead_minutes = payload.reminder_lead_minutes
    row.updated_at = datetime.utcnow(); db.commit(); return get_preferences(user, db)


def process_scheduled_notifications(db):
    now = datetime.utcnow(); today = date.today()
    for task in db.query(SalesTask).filter(SalesTask.status == "Pending", SalesTask.reminder_at.isnot(None), SalesTask.reminder_at <= now).all():
        if not task.assigned_to: continue
        kind = "Meeting Reminder" if task.task_type == "Meeting" else "Task Reminder"
        create_notification(db, task.assigned_to, kind, f"{task.task_type}: {task.title}",
                            f"This task is due {task.due_at.strftime('%b %d, %Y at %I:%M %p')} UTC.", "Task", task.id,
                            "/tasks", f"task-reminder:{task.id}:{task.reminder_at.isoformat()}")
        task.reminder_sent_at = task.reminder_sent_at or now
    for invoice in db.query(Invoice).filter(Invoice.due_date <= today, Invoice.balance_due > 0).all():
        recipients = db.query(User).filter(User.is_active.is_(True), User.role.has(name="Finance Team")).all()
        for user in recipients:
            create_notification(db, user.id, "Payment Due", f"Payment due: {invoice.invoice_number}",
                                f"Outstanding balance {invoice.currency} {float(invoice.balance_due):,.2f} is due for {invoice.client.company_name if invoice.client else 'a client'}.",
                                "Invoice", invoice.id, "/invoices", f"payment-due:{invoice.id}:{invoice.due_date}:{user.id}")
    reminder_date = today + timedelta(days=7)
    for exhibition in db.query(Exhibition).filter(Exhibition.start_date >= today, Exhibition.start_date <= reminder_date, Exhibition.is_archived.is_(False)).all():
        recipients = db.query(User).filter(User.is_active.is_(True), User.role.has(name="Sales Executive")).all()
        for user in recipients:
            create_notification(db, user.id, "Exhibition Reminder", f"Exhibition approaching: {exhibition.name}",
                                f"{exhibition.name} starts on {exhibition.start_date} at {exhibition.venue or 'the configured venue'}.",
                                "Exhibition", exhibition.id, "/exhibitions", f"exhibition-reminder:{exhibition.id}:{user.id}")
    db.commit()
    suppress_legacy_notification_emails(db)
    dispatch_pending_emails(db)


def dispatch_pending_emails(db):
    attempts = db.query(NotificationDeliveryAttempt).filter_by(channel="Email", status="Pending").limit(50).all()
    for attempt in attempts:
        notification = db.query(Notification).filter_by(id=attempt.notification_id).first()
        user = db.query(User).filter_by(id=notification.recipient_id).first() if notification else None
        try:
            if not notification or not user: raise RuntimeError("Notification recipient no longer exists")
            send_email(db, user, notification); attempt.status = "Delivered"; attempt.delivered_at = datetime.utcnow()
        except Exception as exc:
            attempt.status = "Failed"; attempt.error = str(exc)[:500]
        attempt.attempted_at = datetime.utcnow()
    if attempts: db.commit()


def suppress_legacy_notification_emails(db):
    """Prevent queued alerts created by the old email-by-default behaviour from sending."""
    rules = get_plain_setting(db, "notifications.rules", {}) or {}
    allowed_types = set(rules.get("essential_email_types", []))
    attempts = db.query(NotificationDeliveryAttempt).filter_by(channel="Email", status="Pending").all()
    for attempt in attempts:
        notification = db.query(Notification).filter_by(id=attempt.notification_id).first()
        if notification and notification.notification_type in allowed_types:
            continue
        attempt.status = "Suppressed"
        attempt.error = "Internal CRM notification; email delivery is not required."
        attempt.attempted_at = datetime.utcnow()
    if attempts:
        db.commit()
