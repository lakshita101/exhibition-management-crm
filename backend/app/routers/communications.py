import hashlib
import json
import os
import secrets
import smtplib
import urllib.request
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

from fastapi import APIRouter, Depends, Form, HTTPException, Query, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, EmailStr, Field, TypeAdapter, model_validator
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_role
from app.models import (BusinessDocument, Client, CommunicationDeliveryLog, CommunicationTemplate,
                        DocumentVersion, Invoice, OutboundCommunication, SecureDocumentLink, User)

router = APIRouter(prefix="/api/communications", tags=["Communication Management"])
public_router = APIRouter(prefix="/api/shared-documents", tags=["Secure Document Sharing"])
ROLES = ["Sales Executive", "Sales Manager", "Finance Team", "Administrator"]
EMAIL_TYPES = ["Quotation", "Invoice", "Follow-up Reminder", "Payment Reminder", "Meeting Invitation"]
WHATSAPP_TYPES = ["Booking Confirmation", "Payment Reminder", "Exhibition Update", "Document Link", "Customer Support"]
STATUSES = ["Draft", "Scheduled", "Queued", "Sending", "Sent", "Delivered", "Read", "Failed", "Cancelled"]
FINANCE_TYPES = {"Invoice", "Payment Reminder"}
DOCUMENT_STORAGE = Path(__file__).resolve().parents[2] / "document_storage"


class MessagePayload(BaseModel):
    channel: str
    message_type: str
    client_id: int | None = None
    recipient_name: str | None = None
    recipient_address: str = Field(min_length=3)
    subject: str | None = None
    body: str = Field(min_length=1)
    related_module: str | None = None
    related_record_id: int | None = None
    document_id: int | None = None
    scheduled_at: datetime | None = None
    send_now: bool = True
    meeting_start_at: datetime | None = None
    meeting_end_at: datetime | None = None
    @model_validator(mode="after")
    def validate_message(self):
        allowed = EMAIL_TYPES if self.channel == "Email" else WHATSAPP_TYPES if self.channel == "WhatsApp" else []
        if self.message_type not in allowed: raise ValueError("Invalid channel or message type")
        if self.channel == "Email": TypeAdapter(EmailStr).validate_python(self.recipient_address)
        if self.scheduled_at and self.scheduled_at <= datetime.utcnow(): raise ValueError("Scheduled delivery must be in the future")
        if self.meeting_end_at and self.meeting_start_at and self.meeting_end_at <= self.meeting_start_at: raise ValueError("Meeting end must be after its start")
        return self


def allowed_types(user):
    if user.role.name == "Finance Team": return {"Email": ["Invoice", "Payment Reminder"], "WhatsApp": ["Payment Reminder"]}
    if user.role.name == "Sales Executive": return {"Email": ["Quotation", "Follow-up Reminder", "Meeting Invitation"], "WhatsApp": WHATSAPP_TYPES}
    return {"Email": EMAIL_TYPES, "WhatsApp": WHATSAPP_TYPES}


def query_for(db, user):
    query = db.query(OutboundCommunication)
    if user.role.name == "Administrator": return query
    if user.role.name == "Sales Manager":
        return query.join(User, OutboundCommunication.created_by == User.id).filter(or_(User.role.has(name="Sales Executive"), OutboundCommunication.created_by == user.id))
    return query.filter(OutboundCommunication.created_by == user.id)


def serialize(row):
    return {"id": row.id, "communication_id": row.communication_code, "channel": row.channel, "message_type": row.message_type,
            "recipient_name": row.recipient_name, "recipient": row.recipient_address, "subject": row.subject, "body": row.body,
            "status": row.status, "related_module": row.related_module, "related_record_id": row.related_record_id,
            "client": row.client.company_name if row.client else None, "scheduled_at": row.scheduled_at, "sent_at": row.sent_at,
            "delivered_at": row.delivered_at, "read_at": row.read_at, "error": row.error, "retry_count": row.retry_count,
            "sender": row.sender.name, "created_at": row.created_at}


def secure_link(db, document_id, user_id, hours=72):
    document = db.query(BusinessDocument).filter_by(id=document_id, is_archived=False).first()
    if not document: raise HTTPException(status_code=404, detail="Document not found")
    raw = secrets.token_urlsafe(32); digest = hashlib.sha256(raw.encode()).hexdigest()
    db.add(SecureDocumentLink(token_hash=digest, document_id=document.id, created_by=user_id,
                              expires_at=datetime.utcnow()+timedelta(hours=hours), max_downloads=5))
    base = os.getenv("PUBLIC_API_URL", "http://localhost:8000").rstrip("/")
    return f"{base}/api/shared-documents/{raw}"


def email_pdf_attachment(db, row):
    if row.message_type == "Invoice" and row.related_record_id:
        from app.routers.invoices import simple_pdf
        invoice = db.query(Invoice).filter_by(id=row.related_record_id).first()
        if invoice:
            lines = ["GLOBESCTIVE EXHIBITION", f"Invoice {invoice.invoice_number}", f"Client: {invoice.client.company_name if invoice.client else '—'}",
                     f"Invoice date: {invoice.invoice_date}", f"Due date: {invoice.due_date}", f"Total: {invoice.currency} {invoice.amount}",
                     f"Paid: {invoice.currency} {invoice.paid_amount}", f"Balance: {invoice.currency} {invoice.balance_due}"]
            return simple_pdf(lines), f"{invoice.invoice_number}.pdf"
    if row.message_type == "Quotation" and row.related_record_id:
        from app.models import ClientQuotation
        from app.routers.quotations import pdf_bytes
        quote = db.query(ClientQuotation).filter_by(id=row.related_record_id).first()
        if quote: return pdf_bytes(db, quote), f"{quote.quotation_number}.pdf"
    return None, None


def send_email(db, row):
    host=os.getenv("SMTP_HOST");sender=os.getenv("SMTP_FROM_EMAIL") or os.getenv("SMTP_USERNAME")
    if not host or not sender: raise RuntimeError("SMTP is not configured")
    message=EmailMessage();message["From"]=sender;message["To"]=row.recipient_address;message["Subject"]=row.subject or row.message_type;message.set_content(row.body)
    attachment,name=email_pdf_attachment(db,row)
    if attachment: message.add_attachment(attachment,maintype="application",subtype="pdf",filename=name)
    if row.message_type=="Meeting Invitation" and row.event_start_at:
        end=row.event_end_at or row.event_start_at+timedelta(hours=1);ics=f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nMETHOD:REQUEST\r\nBEGIN:VEVENT\r\nUID:{row.communication_code}@globesctive\r\nDTSTART:{row.event_start_at.strftime('%Y%m%dT%H%M%SZ')}\r\nDTEND:{end.strftime('%Y%m%dT%H%M%SZ')}\r\nSUMMARY:{row.subject or 'Meeting'}\r\nDESCRIPTION:{row.body.replace(chr(10),' ')}\r\nEND:VEVENT\r\nEND:VCALENDAR"
        message.add_attachment(ics.encode(),maintype="text",subtype="calendar",filename="meeting.ics")
    use_ssl=os.getenv("SMTP_USE_SSL","false").lower()=="true";client=smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    with client(host,int(os.getenv("SMTP_PORT","587")),timeout=20) as server:
        if not use_ssl and os.getenv("SMTP_USE_TLS","true").lower()=="true":server.starttls()
        if os.getenv("SMTP_USERNAME"):server.login(os.getenv("SMTP_USERNAME"),os.getenv("SMTP_PASSWORD") or "")
        server.send_message(message)


def send_whatsapp(row):
    phone_id=os.getenv("WHATSAPP_PHONE_NUMBER_ID");token=os.getenv("WHATSAPP_ACCESS_TOKEN")
    if not phone_id or not token: raise RuntimeError("WhatsApp Cloud API is not configured")
    url=os.getenv("WHATSAPP_API_URL",f"https://graph.facebook.com/v21.0/{phone_id}/messages")
    payload=json.dumps({"messaging_product":"whatsapp","to":row.recipient_address,"type":"text","text":{"body":row.body}}).encode()
    request=urllib.request.Request(url,data=payload,method="POST",headers={"Authorization":f"Bearer {token}","Content-Type":"application/json"})
    with urllib.request.urlopen(request,timeout=20) as response:
        data=json.loads(response.read());return data.get("messages",[{}])[0].get("id")


def dispatch(db, row):
    row.status="Sending";row.error=None;db.flush()
    try:
        provider_id=send_whatsapp(row) if row.channel=="WhatsApp" else (send_email(db,row) or None)
        row.status="Sent";row.sent_at=datetime.utcnow();row.provider_message_id=provider_id
        db.add(CommunicationDeliveryLog(communication_id=row.id,status="Sent",provider_response=json.dumps({"provider_message_id":provider_id})))
    except Exception as exc:
        row.status="Failed";row.failed_at=datetime.utcnow();row.error=str(exc)[:500];row.retry_count+=1
        db.add(CommunicationDeliveryLog(communication_id=row.id,status="Failed",provider_response=row.error))


@router.get("/options")
def options(user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    clients=db.query(Client).filter_by(is_archived=False)
    if user.role.name=="Sales Executive":clients=clients.filter(Client.assigned_to==user.id)
    return {"types":allowed_types(user),"statuses":STATUSES,"whatsapp_available":bool(os.getenv("WHATSAPP_PHONE_NUMBER_ID") and os.getenv("WHATSAPP_ACCESS_TOKEN")),
            "clients":[{"id":x.id,"name":x.company_name,"email":x.email,"phone":x.phone} for x in clients.order_by(Client.company_name).all()],
            "documents":[{"id":x.id,"name":x.name,"code":x.document_code} for x in db.query(BusinessDocument).filter_by(is_archived=False).order_by(BusinessDocument.name).all()]}


@router.get("")
def list_messages(channel:str|None=None,message_status:str|None=Query(None,alias="status"),user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    query=query_for(db,user)
    if channel:query=query.filter(OutboundCommunication.channel==channel)
    if message_status:query=query.filter(OutboundCommunication.status==message_status)
    return [serialize(x) for x in query.order_by(OutboundCommunication.created_at.desc()).limit(250).all()]


@router.post("",status_code=status.HTTP_201_CREATED)
def create(payload:MessagePayload,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    if payload.message_type not in allowed_types(user).get(payload.channel,[]):raise HTTPException(status_code=403,detail="This communication type is not allowed for your role")
    client=None
    if payload.client_id:
        client=db.query(Client).filter_by(id=payload.client_id,is_archived=False).first()
        if not client:raise HTTPException(status_code=404,detail="Client not found")
        if user.role.name=="Sales Executive" and client.assigned_to!=user.id:raise HTTPException(status_code=403,detail="Client is not assigned to you")
    body=payload.body
    if payload.document_id:body=f"{body}\n\nSecure document link: {secure_link(db,payload.document_id,user.id)}"
    state="Scheduled" if payload.scheduled_at else "Queued" if payload.send_now else "Draft"
    row=OutboundCommunication(channel=payload.channel,message_type=payload.message_type,recipient_name=payload.recipient_name,
        recipient_address=payload.recipient_address.strip(),subject=payload.subject,body=body,status=state,related_module=payload.related_module,
        related_record_id=payload.related_record_id,client_id=payload.client_id,document_id=payload.document_id,scheduled_at=payload.scheduled_at,
        queued_at=datetime.utcnow() if state=="Queued" else None,event_start_at=payload.meeting_start_at,event_end_at=payload.meeting_end_at,created_by=user.id)
    db.add(row);db.flush();row.communication_code=f"COMM-{row.id:07d}"
    db.add(CommunicationDeliveryLog(communication_id=row.id,status=state));db.commit();db.refresh(row);return serialize(row)


@router.post("/{message_id}/send")
def queue_send(message_id:int,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    row=query_for(db,user).filter(OutboundCommunication.id==message_id).first()
    if not row:raise HTTPException(status_code=404,detail="Communication not found")
    if row.status not in {"Draft","Failed"}:raise HTTPException(status_code=409,detail="Only Draft or Failed messages can be queued")
    row.status="Queued";row.queued_at=datetime.utcnow();row.error=None;db.add(CommunicationDeliveryLog(communication_id=row.id,status="Queued"));db.commit();return serialize(row)


@router.post("/{message_id}/cancel")
def cancel(message_id:int,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    row=query_for(db,user).filter(OutboundCommunication.id==message_id).first()
    if not row:raise HTTPException(status_code=404,detail="Communication not found")
    if row.status not in {"Draft","Scheduled","Queued"}:raise HTTPException(status_code=409,detail="This communication can no longer be cancelled")
    row.status="Cancelled";db.add(CommunicationDeliveryLog(communication_id=row.id,status="Cancelled"));db.commit();return serialize(row)


@router.post("/webhooks/whatsapp")
def whatsapp_webhook(payload:dict,db:Session=Depends(get_db)):
    for entry in payload.get("entry",[]):
        for change in entry.get("changes",[]):
            for item in change.get("value",{}).get("statuses",[]):
                row=db.query(OutboundCommunication).filter_by(provider_message_id=item.get("id")).first()
                if row and item.get("status") in {"sent","delivered","read","failed"}:
                    value=item["status"].title();row.status=value
                    if value=="Delivered":row.delivered_at=datetime.utcnow()
                    if value=="Read":row.read_at=datetime.utcnow()
                    if value=="Failed":row.failed_at=datetime.utcnow()
                    db.add(CommunicationDeliveryLog(communication_id=row.id,status=value,provider_response=json.dumps(item)))
    db.commit();return {"received":True}


@public_router.get("/{token}")
def shared_document(token:str,db:Session=Depends(get_db)):
    digest=hashlib.sha256(token.encode()).hexdigest();link=db.query(SecureDocumentLink).filter_by(token_hash=digest).first()
    if not link or link.revoked_at or link.expires_at<datetime.utcnow() or link.download_count>=link.max_downloads:raise HTTPException(status_code=410,detail="This document link is invalid or expired")
    document=db.query(BusinessDocument).filter_by(id=link.document_id,is_archived=False).first()
    version=db.query(DocumentVersion).filter_by(document_id=document.id,version_number=document.current_version).first() if document else None
    if not version:raise HTTPException(status_code=404,detail="Document not found")
    link.download_count+=1;db.commit();return FileResponse(DOCUMENT_STORAGE/version.stored_name,media_type=version.content_type,filename=version.original_name)


def process_communication_queue(db):
    now=datetime.utcnow();rows=db.query(OutboundCommunication).filter(or_(OutboundCommunication.status=="Queued",(OutboundCommunication.status=="Scheduled")&(OutboundCommunication.scheduled_at<=now))).limit(25).all()
    for row in rows:dispatch(db,row)
    if rows:db.commit()
