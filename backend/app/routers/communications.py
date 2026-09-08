import hashlib
import hmac
import json
import os
import re
import secrets
from app import email_transport as smtplib
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from pydantic import BaseModel, EmailStr, TypeAdapter, model_validator
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.config import is_public_https_origin
from app.dependencies import get_current_user, require_role
from app.models import (BusinessDocument, Client, CommunicationDeliveryLog,
                        DocumentAuditLog, DocumentVersion, Invoice, OutboundCommunication, SecureDocumentLink, SystemTemplate, User)
from app.routers.documents import STORAGE_NAMESPACE as DOCUMENT_STORAGE, store_file
from app.settings_service import smtp_settings, whatsapp_settings
from app.storage import delete as delete_file, exists, file_response, read_bytes
from app.document_files import resolve_document_version

router = APIRouter(prefix="/api/communications", tags=["Communication Management"])
public_router = APIRouter(prefix="/api/shared-documents", tags=["Secure Document Sharing"])
ROLES = ["Sales Executive", "Sales Manager", "Finance Team", "Administrator"]
EMAIL_TYPES = ["Quotation", "Invoice", "Follow-up Reminder", "Payment Reminder", "Meeting Invitation"]
WHATSAPP_TYPES = ["Booking Confirmation", "Payment Reminder", "Exhibition Update", "Document Link", "Customer Support"]
STATUSES = ["Draft", "Scheduled", "Queued", "Sending", "Sent", "Delivered", "Read", "Failed", "Cancelled"]
FINANCE_TYPES = {"Invoice", "Payment Reminder"}


class MessagePayload(BaseModel):
    channel: str
    message_type: str
    client_id: int
    recipient_name: str | None = None
    # Accepted for backward compatibility with older clients, but deliberately
    # ignored by the API. Delivery addresses are always resolved from client_id.
    recipient_address: str | None = None
    subject: str | None = None
    body: str = ""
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
        if not self.body.strip(): raise ValueError("Message body is required")
        if self.scheduled_at:
            # Browser date-time values are submitted as ISO-8601 timestamps with
            # an offset. Store them as naive UTC because the existing SQLite
            # columns and scheduler use naive UTC throughout the application.
            if self.scheduled_at.tzinfo is not None:
                self.scheduled_at = self.scheduled_at.astimezone(timezone.utc).replace(tzinfo=None)
            if self.scheduled_at <= datetime.utcnow():
                raise ValueError("Scheduled delivery must be in the future")
        if self.meeting_end_at and self.meeting_start_at and self.meeting_end_at <= self.meeting_start_at: raise ValueError("Meeting end must be after its start")
        return self


def allowed_types(user):
    if user.role.name == "Finance Team": return {"Email": ["Invoice", "Payment Reminder"], "WhatsApp": ["Payment Reminder"]}
    if user.role.name == "Sales Executive": return {"Email": ["Quotation", "Follow-up Reminder", "Meeting Invitation"], "WhatsApp": WHATSAPP_TYPES}
    return {"Email": EMAIL_TYPES, "WhatsApp": WHATSAPP_TYPES}


def normalize_whatsapp_recipient(value, default_country_code=None):
    recipient=re.sub(r"\D","",value or "")
    if recipient.startswith("00"): recipient=recipient[2:]
    default_country_code=re.sub(r"\D","",default_country_code if default_country_code is not None else os.getenv("WHATSAPP_DEFAULT_COUNTRY_CODE",""))
    if len(recipient)==10 and default_country_code: recipient=f"{default_country_code}{recipient}"
    if not 8<=len(recipient)<=15:
        raise ValueError("WhatsApp number must contain 8 to 15 digits and include the country code")
    return recipient


def client_recipient(db, client, channel):
    """Resolve a delivery address only from the selected CRM client record."""
    if channel == "Email":
        address = (client.email or "").strip()
        if not address:
            raise HTTPException(status_code=422, detail="The selected client does not have a saved email address")
        try:
            TypeAdapter(EmailStr).validate_python(address)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="The selected client's saved email address is invalid") from exc
        return address
    if channel == "WhatsApp":
        if not (client.phone or "").strip():
            raise HTTPException(status_code=422, detail="The selected client does not have a saved WhatsApp number")
        try:
            return normalize_whatsapp_recipient(client.phone, whatsapp_settings(db)["default_country_code"])
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=f"The selected client's saved WhatsApp number is invalid: {exc}") from exc
    raise HTTPException(status_code=422, detail="Invalid communication channel")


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


def uploaded_attachment(db, row):
    if not row.document_id:
        return None, None, None
    document = db.query(BusinessDocument).filter_by(id=row.document_id, is_archived=False).first()
    version = db.query(DocumentVersion).filter_by(
        document_id=document.id, version_number=document.current_version
    ).first() if document else None
    try:
        version = resolve_document_version(db, version)
    except HTTPException as exc:
        raise RuntimeError("The communication attachment could not be found") from exc
    return read_bytes("document_storage", version.stored_name), version.original_name, version.content_type


def send_email(db, row):
    config=smtp_settings(db);host=config["host"];sender=config["sender"]
    if not host or not sender: raise RuntimeError("SMTP is not configured")
    message=EmailMessage();message["From"]=sender;message["To"]=row.recipient_address;message["Subject"]=row.subject or row.message_type;message.set_content(row.body)
    attachment,name,content_type=uploaded_attachment(db,row)
    if attachment:
        maintype, subtype = (content_type or "application/octet-stream").split("/", 1)
        message.add_attachment(attachment,maintype=maintype,subtype=subtype,filename=name)
    else:
        attachment,name=email_pdf_attachment(db,row)
        if attachment: message.add_attachment(attachment,maintype="application",subtype="pdf",filename=name)
    if row.message_type=="Meeting Invitation" and row.event_start_at:
        end=row.event_end_at or row.event_start_at+timedelta(hours=1);ics=f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nMETHOD:REQUEST\r\nBEGIN:VEVENT\r\nUID:{row.communication_code}@globesctive\r\nDTSTART:{row.event_start_at.strftime('%Y%m%dT%H%M%SZ')}\r\nDTEND:{end.strftime('%Y%m%dT%H%M%SZ')}\r\nSUMMARY:{row.subject or 'Meeting'}\r\nDESCRIPTION:{row.body.replace(chr(10),' ')}\r\nEND:VEVENT\r\nEND:VCALENDAR"
        message.add_attachment(ics.encode(),maintype="text",subtype="calendar",filename="meeting.ics")
    use_ssl=config["use_ssl"];client=smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    with client(host,config["port"],timeout=20) as server:
        if not use_ssl and config["use_tls"]:server.starttls()
        if config["username"]:server.login(config["username"],config["password"] or "")
        server.send_message(message)


def upload_whatsapp_media(db,row,phone_id,token,version_name=None):
    document=db.query(BusinessDocument).filter_by(id=row.document_id,is_archived=False).first()
    version=db.query(DocumentVersion).filter_by(document_id=document.id,version_number=document.current_version).first() if document else None
    try:
        version=resolve_document_version(db,version)
    except HTTPException as exc:
        raise RuntimeError("The selected WhatsApp attachment could not be found") from exc
    boundary=f"----Globesctive{secrets.token_hex(12)}"
    parts=[]
    def field(name,value):
        parts.extend([f"--{boundary}\r\n".encode(),f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),str(value).encode(),b"\r\n"])
    field("messaging_product","whatsapp")
    parts.extend([f"--{boundary}\r\n".encode(),f'Content-Disposition: form-data; name="file"; filename="{version.original_name}"\r\n'.encode(),f"Content-Type: {version.content_type}\r\n\r\n".encode(),read_bytes("document_storage",version.stored_name),b"\r\n",f"--{boundary}--\r\n".encode()])
    version_name=version_name or os.getenv("WHATSAPP_GRAPH_VERSION","v25.0")
    request=urllib.request.Request(f"https://graph.facebook.com/{version_name}/{phone_id}/media",data=b"".join(parts),method="POST",headers={"Authorization":f"Bearer {token}","Content-Type":f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(request,timeout=30) as response:
            media_id=json.loads(response.read()).get("id")
        if not media_id: raise RuntimeError("Meta did not return a media ID for the uploaded attachment")
        return media_id,version
    except urllib.error.HTTPError as exc:
        raw=exc.read().decode("utf-8","replace")
        try:
            error=json.loads(raw).get("error",{});detail=error.get("error_data",{}).get("details") or error.get("message") or raw
            if error.get("code"): detail=f"Meta error {error['code']}: {detail}"
        except json.JSONDecodeError: detail=raw
        raise RuntimeError(f"WhatsApp media upload failed with HTTP {exc.code}: {detail[:350]}") from exc


def send_whatsapp(db,row):
    config=whatsapp_settings(db);phone_id=config["phone_id"];token=config["access_token"]
    if not phone_id or not token: raise RuntimeError("WhatsApp Cloud API is not configured")
    url=config["api_url"] or f"https://graph.facebook.com/{config['graph_version']}/{phone_id}/messages"
    recipient=normalize_whatsapp_recipient(row.recipient_address,config["default_country_code"])
    media_id=media_version=None
    if getattr(row,"document_id",None): media_id,media_version=upload_whatsapp_media(db,row,phone_id,token,config["graph_version"])
    template_name=str(config.get("template_name") or "").strip()
    if template_name:
        components=[]
        if media_id:
            media_type="image" if media_version.content_type.startswith("image/") else "document"
            parameter={"type":media_type,media_type:{"id":media_id}}
            if media_type=="document": parameter[media_type]["filename"]=media_version.original_name
            components.append({"type":"header","parameters":[parameter]})
        if config.get("template_include_body"):
            components.append({"type":"body","parameters":[{"type":"text","text":row.body}]})
        template={"name":template_name,"language":{"code":str(config.get("template_language") or "en_US")}}
        if components: template["components"]=components
        payload_data={"messaging_product":"whatsapp","recipient_type":"individual","to":recipient,"type":"template","template":template}
    elif media_id:
        media_type="image" if media_version.content_type.startswith("image/") else "document"
        media={"id":media_id,"caption":row.body or ""}
        if media_type=="document": media["filename"]=media_version.original_name
        payload_data={"messaging_product":"whatsapp","recipient_type":"individual","to":recipient,"type":media_type,media_type:media}
    else: payload_data={"messaging_product":"whatsapp","recipient_type":"individual","to":recipient,"type":"text","text":{"preview_url":False,"body":row.body}}
    payload=json.dumps(payload_data).encode()
    request=urllib.request.Request(url,data=payload,method="POST",headers={"Authorization":f"Bearer {token}","Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(request,timeout=20) as response:
            data=json.loads(response.read());provider_id=data.get("messages",[{}])[0].get("id")
            if not provider_id: raise RuntimeError("Meta accepted the request but did not return a WhatsApp message ID")
            return provider_id
    except urllib.error.HTTPError as exc:
        raw=exc.read().decode("utf-8","replace")
        try:
            error=json.loads(raw).get("error",{})
            detail=error.get("error_user_msg") or error.get("error_data",{}).get("details") or error.get("message") or raw
            if error.get("code"): detail=f"Meta error {error['code']}: {detail}"
        except json.JSONDecodeError: detail=raw
        raise RuntimeError(f"WhatsApp Cloud API returned HTTP {exc.code}: {detail[:350]}") from exc


def dispatch(db, row):
    row.status="Sending";row.error=None;db.flush()
    try:
        provider_id=send_whatsapp(db,row) if row.channel=="WhatsApp" else (send_email(db,row) or None)
        row.provider_message_id=provider_id
        if row.channel=="WhatsApp":
            # A successful /messages response only means Meta accepted the
            # request. `sent`, `delivered`, `read` and asynchronous failures
            # are authoritative only when received through the webhook.
            row.status="Sending"
            db.add(CommunicationDeliveryLog(communication_id=row.id,status="Accepted by Meta",provider_response=json.dumps({"provider_message_id":provider_id})))
        else:
            row.status="Sent";row.sent_at=datetime.utcnow()
            db.add(CommunicationDeliveryLog(communication_id=row.id,status="Sent"))
    except Exception as exc:
        row.status="Failed";row.failed_at=datetime.utcnow();row.error=str(exc)[:500];row.retry_count+=1
        db.add(CommunicationDeliveryLog(communication_id=row.id,status="Failed",provider_response=row.error))


@router.get("/options")
def options(user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    clients=db.query(Client).filter_by(is_archived=False)
    if user.role.name=="Sales Executive":clients=clients.filter(Client.assigned_to==user.id)
    public_url=os.getenv("PUBLIC_API_URL","").strip().rstrip("/")
    webhook_configured=bool(os.getenv("WHATSAPP_WEBHOOK_VERIFY_TOKEN") and is_public_https_origin(public_url))
    whatsapp=whatsapp_settings(db)
    return {"types":allowed_types(user),"statuses":STATUSES,"whatsapp_available":bool(whatsapp["phone_id"] and whatsapp["access_token"]),
            "whatsapp_webhook_configured":webhook_configured,
            "whatsapp_webhook_url":f"{public_url}/api/communications/webhooks/whatsapp" if webhook_configured else None,
            "whatsapp_template_configured":bool(str(whatsapp.get("template_name") or "").strip()),
            "clients":[{"id":x.id,"name":x.company_name,"email":x.email,"phone":x.phone} for x in clients.order_by(Client.company_name).all()],
            "message_templates":[{"id":x.id,"name":x.name,"subject":x.subject,"body":x.body}
                                 for x in db.query(SystemTemplate).filter_by(template_type="Message",is_active=True).order_by(SystemTemplate.name).all()]}


@router.get("")
def list_messages(channel:str|None=None,message_status:str|None=Query(None,alias="status"),user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    query=query_for(db,user)
    if channel:query=query.filter(OutboundCommunication.channel==channel)
    if message_status:query=query.filter(OutboundCommunication.status==message_status)
    return [serialize(x) for x in query.order_by(OutboundCommunication.created_at.desc()).limit(250).all()]


@router.post("",status_code=status.HTTP_201_CREATED)
def create(payload:MessagePayload,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    if payload.message_type not in allowed_types(user).get(payload.channel,[]):raise HTTPException(status_code=403,detail="This communication type is not allowed for your role")
    client=db.query(Client).filter_by(id=payload.client_id,is_archived=False).first()
    if not client:raise HTTPException(status_code=404,detail="Client not found")
    if user.role.name=="Sales Executive" and client.assigned_to!=user.id:raise HTTPException(status_code=403,detail="Client is not assigned to you")
    recipient_address=client_recipient(db,client,payload.channel)
    body=payload.body
    state="Scheduled" if payload.scheduled_at else "Queued" if payload.send_now else "Draft"
    row=OutboundCommunication(channel=payload.channel,message_type=payload.message_type,recipient_name=client.company_name,
        recipient_address=recipient_address,subject=payload.subject,body=body,status=state,related_module=payload.related_module,
        related_record_id=payload.related_record_id,client_id=payload.client_id,document_id=payload.document_id,scheduled_at=payload.scheduled_at,
        queued_at=datetime.utcnow() if state=="Queued" else None,event_start_at=payload.meeting_start_at,event_end_at=payload.meeting_end_at,
        created_by=user.id)
    db.add(row);db.flush();row.communication_code=f"COMM-{row.id:07d}"
    db.add(CommunicationDeliveryLog(communication_id=row.id,status="Created"))
    if state!="Draft": db.add(CommunicationDeliveryLog(communication_id=row.id,status=state))
    db.commit();db.refresh(row);return serialize(row)


@router.post("/with-attachment", status_code=status.HTTP_201_CREATED)
async def create_with_attachment(payload: str = Form(...), attachment: UploadFile = File(...),
                                 user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    """Create a communication and its direct desktop attachment atomically."""
    try:
        parsed = MessagePayload.model_validate(json.loads(payload))
    except (json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="The communication form is invalid") from exc
    if parsed.document_id:
        raise HTTPException(status_code=422, detail="Select a new attachment from your device")
    original, stored, mime, extension, size = await store_file(attachment)
    try:
        document_type = "Quotation" if parsed.message_type == "Quotation" else "Invoice" if parsed.message_type == "Invoice" else "Agreement"
        document = BusinessDocument(
            name=Path(original).stem, document_type=document_type,
            description=f"Attachment for {parsed.message_type}",
            related_module=parsed.related_module or "Client",
            related_record_id=parsed.related_record_id, client_id=parsed.client_id,
            uploaded_by=user.id,
        )
        db.add(document); db.flush(); document.document_code=f"DOC-{document.id:06d}"
        db.add(DocumentVersion(document_id=document.id,version_number=1,original_name=original,
            stored_name=stored,content_type=mime,extension=extension,size_bytes=size,uploaded_by=user.id))
        db.add(DocumentAuditLog(document_id=document.id,actor_id=user.id,action="uploaded",
            details=json.dumps({"version":1,"filename":original,"source":"Communication"})))
        parsed.document_id=document.id
        return create(parsed,user,db)
    except Exception:
        db.rollback()
        delete_file("document_storage",stored)
        raise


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


@router.get("/webhooks/whatsapp")
def verify_whatsapp_webhook(
    mode:str|None=Query(None,alias="hub.mode"),
    verify_token:str|None=Query(None,alias="hub.verify_token"),
    challenge:str|None=Query(None,alias="hub.challenge"),
):
    expected=os.getenv("WHATSAPP_WEBHOOK_VERIFY_TOKEN")
    if not expected: raise HTTPException(status_code=503,detail="WhatsApp webhook verification is not configured")
    if mode!="subscribe" or not secrets.compare_digest(verify_token or "",expected):
        raise HTTPException(status_code=403,detail="WhatsApp webhook verification failed")
    return Response(content=challenge or "",media_type="text/plain")


@router.post("/webhooks/whatsapp")
async def whatsapp_webhook(request:Request,db:Session=Depends(get_db)):
    body=await request.body()
    app_secret=os.getenv("WHATSAPP_APP_SECRET")
    signature=request.headers.get("x-hub-signature-256","")
    if app_secret:
        expected="sha256="+hmac.new(app_secret.encode(),body,hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature,expected): raise HTTPException(status_code=401,detail="Invalid WhatsApp webhook signature")
    try: payload=json.loads(body)
    except json.JSONDecodeError: raise HTTPException(status_code=400,detail="Invalid WhatsApp webhook payload")
    rank={"Sent":1,"Delivered":2,"Read":3}
    for entry in payload.get("entry",[]):
        for change in entry.get("changes",[]):
            for item in change.get("value",{}).get("statuses",[]):
                row=db.query(OutboundCommunication).filter_by(provider_message_id=item.get("id")).first()
                if row and item.get("status") in {"sent","delivered","read","failed"}:
                    value=item["status"].title()
                    if value=="Failed" or rank.get(value,0)>=rank.get(row.status,0): row.status=value
                    if value=="Sent" and not row.sent_at: row.sent_at=datetime.utcnow()
                    if value=="Delivered":row.delivered_at=datetime.utcnow()
                    if value=="Read":
                        row.delivered_at=row.delivered_at or datetime.utcnow()
                        row.read_at=datetime.utcnow()
                    if value=="Failed":
                        row.failed_at=datetime.utcnow()
                        errors=item.get("errors") or change.get("value",{}).get("errors") or []
                        if errors:
                            error=errors[0]
                            details=error.get("error_data",{}).get("details") or error.get("message") or error.get("title") or "Delivery failed"
                            row.error=f"Meta error {error.get('code','unknown')}: {details}"[:500]
                        else: row.error="Meta reported that the WhatsApp message failed"
                    db.add(CommunicationDeliveryLog(communication_id=row.id,status=value,provider_response=json.dumps(item)))
    db.commit();return {"received":True}


@public_router.get("/{token}")
def shared_document(token:str,db:Session=Depends(get_db)):
    digest=hashlib.sha256(token.encode()).hexdigest();link=db.query(SecureDocumentLink).filter_by(token_hash=digest).first()
    if not link or link.revoked_at or link.expires_at<datetime.utcnow() or link.download_count>=link.max_downloads:raise HTTPException(status_code=410,detail="This document link is invalid or expired")
    document=db.query(BusinessDocument).filter_by(id=link.document_id,is_archived=False).first()
    version=db.query(DocumentVersion).filter_by(document_id=document.id,version_number=document.current_version).first() if document else None
    version=resolve_document_version(db,version)
    link.download_count+=1;db.commit();return file_response("document_storage",version.stored_name,version.content_type,version.original_name)


def process_communication_queue(db):
    now=datetime.utcnow();rows=db.query(OutboundCommunication).filter(or_(OutboundCommunication.status=="Queued",(OutboundCommunication.status=="Scheduled")&(OutboundCommunication.scheduled_at<=now))).limit(25).all()
    for row in rows:dispatch(db,row)
    if rows:db.commit()
