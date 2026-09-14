import json
import hashlib
import os
import secrets
from app import email_transport as smtplib
import uuid
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from email.message import EmailMessage
from io import BytesIO
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, EmailStr, Field, model_validator
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_role
from app.models import (Booth, BoothAuditLog, BoothBooking, BusinessDocument, Client, ClientQuotation, DesignRequest, DesignTask, DesignVersion,
                        DocumentVersion, Exhibition, Invoice, Lead,
                        InvoiceLineItem, QuotationDeliveryLog, QuotationLineItem, QuotationRevision,
                        QuotationAttachment, QuotationResponseToken, QuotationStatusHistory, User)
from app.routers.notifications import create_notification, notify_managers
from app.settings_service import smtp_settings
from app.config import data_path, external_action_url
from app.storage import copy as copy_file, delete as delete_file, exists, file_response, write_bytes
from app.document_files import resolve_document_version

router = APIRouter(prefix="/api/quotations", tags=["Quotation Management"])
public_router = APIRouter(prefix="/api/quotation-response", tags=["Quotation Client Response"])
ROLES = ["Sales Executive", "Sales Manager", "Managing Director", "Administrator"]
SERVICES = ["Booth Rental", "Fabrication", "Graphics + Logo", "Manpower", "Transportation", "Booth Pictures / Design", "Furniture", "Lighting", "Electricity", "Internet", "Cleaning", "Security", "Logistics", "Additional Services", "Others"]
DESIGN_SERVICES = ["Booth Rental", "Booth Pictures / Design", "Graphics + Logo", "TV / LED", "Counters", "Display Units", "Reception Desk", "Meeting Rooms", "Storage", "Lighting", "Furniture", "Special Structures", "Fabrication", "Electricity", "Internet", "Cleaning", "Security", "Logistics", "Additional Services", "Others"]
ALL_SERVICES = set(SERVICES) | set(DESIGN_SERVICES)
DESIGN_UPLOADS = data_path("quotation_uploads")
DESIGN_UPLOADS.mkdir(parents=True, exist_ok=True)
DOCUMENT_STORAGE = data_path("document_storage")
DESIGN_FILE_TYPES = {"application/pdf", "image/jpeg", "image/png", "image/webp"}


class LinePayload(BaseModel):
    service: str
    description: str | None = None
    quantity: Decimal = Field(gt=0)
    unit: str = "Unit"
    unit_price: Decimal = Field(ge=0)
    discount: Decimal = Field(default=0, ge=0)
    gst_rate: Decimal = Field(default=18, ge=0, le=100)


class QuotePayload(BaseModel):
    client_id: int
    design_request_id: int | None = None
    exhibition_id: int | None = None
    booth_id: int | None = None
    issue_date: date
    expiry_date: date
    currency: str = "INR"
    discount: Decimal = Field(default=0, ge=0)
    notes: str | None = None
    booth_details: str | None = None
    manpower_details: str | None = None
    transportation_details: str | None = None
    line_items: list[LinePayload] = Field(min_length=1)

    @model_validator(mode="after")
    def valid_expiry(self):
        if self.expiry_date <= self.issue_date: raise ValueError("Expiry date must be after issue date")
        return self


class DecisionPayload(BaseModel):
    comments: str | None = None


class NegotiationPayload(BaseModel):
    summary: str = Field(min_length=3, max_length=2000)
    agreed_terms: str | None = Field(default=None, max_length=2000)
    next_follow_up: datetime | None = None


class DeliveryPayload(BaseModel):
    recipient: EmailStr | None = None
    subject: str = Field(min_length=1)
    message: str | None = None


def money(value): return Decimal(value or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def quote_query(db, user):
    query=db.query(ClientQuotation)
    return query.filter(ClientQuotation.sales_executive_id==user.id) if user.role.name=="Sales Executive" else query


def get_quote(db, quote_id, user):
    quote=quote_query(db,user).filter(ClientQuotation.id==quote_id).first()
    if not quote: raise HTTPException(status_code=404,detail="Quotation not found")
    return quote


def calculate(items, quote_discount):
    rows=[];subtotal=Decimal(0);tax=Decimal(0)
    for item in items:
        if item.service not in ALL_SERVICES: raise HTTPException(status_code=422,detail=f"Invalid service: {item.service}")
        if item.service == "Others" and not (item.description or "").strip():
            raise HTTPException(status_code=422,detail="Describe the custom service selected under Others")
        base=money(item.quantity*item.unit_price)
        if item.discount>base: raise HTTPException(status_code=422,detail="Line-item discount cannot exceed its subtotal")
        item_tax=money((base-item.discount)*item.gst_rate/Decimal(100));line_total=money(base-item.discount+item_tax)
        rows.append((item,item_tax,line_total));subtotal+=base;tax+=item_tax
    if quote_discount>subtotal: raise HTTPException(status_code=422,detail="Quotation discount cannot exceed subtotal")
    return rows,money(subtotal),money(tax),money(subtotal+tax-quote_discount)


def snapshot(db,quote):
    lines=db.query(QuotationLineItem).filter_by(quotation_id=quote.id).all()
    return {"quote_number":quote.quotation_number,"status":quote.status,"revision":quote.revision_number,"client_id":quote.client_id,"design_request_id":quote.design_request_id,"exhibition_id":quote.exhibition_id,"booth_id":quote.booth_id,"booth_details":quote.booth_details,"manpower_details":quote.manpower_details,"transportation_details":quote.transportation_details,"issue_date":str(quote.issue_date),"expiry_date":str(quote.expiry_date),"currency":quote.currency,"subtotal":str(quote.subtotal),"gst_amount":str(quote.gst_amount),"discount":str(quote.discount),"amount":str(quote.amount),"notes":quote.notes,"line_items":[{"service":x.service,"description":x.description,"quantity":str(x.quantity),"unit":x.unit,"unit_price":str(x.unit_price),"discount":str(x.discount),"gst_rate":str(x.gst_rate),"tax_amount":str(x.tax_amount),"line_total":str(x.line_total)} for x in lines]}


def history(db,quote,user,status_value,comments=None): db.add(QuotationStatusHistory(quotation_id=quote.id,actor_id=user.id,status=status_value,comments=comments))


def set_client_stage(client, design_stage, booth_stage):
    client.workflow_stage = design_stage if client.client_type == "Design Client" else booth_stage


def sync_design_lead(db, quote, quote_status):
    """Keep quotation states outside the deliberately short Lead workflow."""
    if not quote.design_request_id:
        return
    request = db.query(DesignRequest).filter_by(id=quote.design_request_id).first()
    lead = db.query(Lead).filter_by(id=request.lead_id).first() if request and request.lead_id else None
    if not lead:
        return
    if lead.status == "Converted":
        return
    if quote_status in {"Draft", "Pending Approval", "Approved", "Sent", "Negotiation", "Accepted", "Rejected", "Converted"}:
        lead.status = "Design Approved"


def send_email(db, recipient, subject, message, attachment, filename, response_url):
    config=smtp_settings(db);host=config["host"];port=config["port"];username=config["username"];password=config["password"]
    sender=config["sender"];use_tls=config["use_tls"];use_ssl=config["use_ssl"]
    if not host or not sender: raise RuntimeError("Email is not configured. Set SMTP_HOST and SMTP_FROM_EMAIL (plus SMTP credentials if required).")
    email=EmailMessage();email["From"]=sender;email["To"]=recipient;email["Subject"]=subject
    plain=f"{message or 'Please find your quotation attached.'}\n\nReview and respond: {response_url}"
    email.set_content(plain);email.add_alternative(f"<p>{message or 'Please find your quotation attached.'}</p><p><a href=\"{response_url}\" style=\"padding:12px 18px;background:#2563eb;color:white;text-decoration:none;border-radius:6px\">Review quotation</a></p><p>You can accept or reject the quotation from this secure page.</p>",subtype="html")
    email.add_attachment(attachment,maintype="application",subtype="pdf",filename=filename)
    smtp_class=smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    with smtp_class(host,port,timeout=20) as server:
        if not use_ssl and use_tls: server.starttls()
        if username: server.login(username,password or "")
        server.send_message(email)


def convert_accepted_quote(db,quote,actor):
    client=db.query(Client).filter_by(id=quote.client_id).first()
    if not client: raise HTTPException(status_code=404,detail="Client not found")
    booth=None;booking=None
    if client.client_type == "Booth Client":
        if not quote.booth_id: raise HTTPException(status_code=409,detail="A Booth Client quotation must be linked to a booth")
        booth=db.query(Booth).filter_by(id=quote.booth_id).first()
        if not booth: raise HTTPException(status_code=404,detail="The selected booth no longer exists")
    else:
        request=db.query(DesignRequest).filter_by(id=quote.design_request_id,client_id=client.id).first()
        if not request or not request.approved_at:
            raise HTTPException(status_code=409,detail="The client design must be approved before quotation conversion")
    if booth:
        booking=db.query(BoothBooking).filter_by(id=quote.booth_booking_id).first() if quote.booth_booking_id else None
        if not booking:
            booking=db.query(BoothBooking).filter(BoothBooking.booth_id==booth.id,BoothBooking.client_id==quote.client_id,BoothBooking.status.in_(["Reserved","Payment Pending","Booked","Confirmed","Occupied"])).order_by(BoothBooking.id.desc()).first()
        if not booking:
            raise HTTPException(status_code=409,detail="The Booth Client must have an active reservation before accepting the quotation")
        if booking.client_id!=quote.client_id: raise HTTPException(status_code=409,detail="The linked booth reservation belongs to another client")
        quote.booth_booking_id=booking.id;booking.quotation_id=quote.id
        if booking.status == "Reserved": booking.status="Booked"
        if booth.booking_status == "Reserved": booth.booking_status="Booked"
        booth.availability_status="Reserved"
    invoice=db.query(Invoice).filter_by(quotation_id=quote.id).first()
    if not invoice:
        invoice=Invoice(invoice_number="PENDING",client_id=quote.client_id,quotation_id=quote.id,
            exhibition=db.query(Exhibition).filter_by(id=quote.exhibition_id).first().name if quote.exhibition_id and db.query(Exhibition).filter_by(id=quote.exhibition_id).first() else None,
            amount=quote.amount,subtotal=quote.subtotal,gst_amount=quote.gst_amount,discount=quote.discount,
            balance_due=quote.amount,paid_amount=0,currency=quote.currency,status="Generated",invoice_date=date.today(),
            due_date=date.today().fromordinal(date.today().toordinal()+7),issued_at=datetime.utcnow(),generated_at=datetime.utcnow(),
            booth_booking_id=booking.id if booking else None)
        db.add(invoice);db.flush();invoice.invoice_number=f"INV-{datetime.utcnow().year}-{invoice.id:06d}"
        if booking: booking.invoice_id=invoice.id
        for line in db.query(QuotationLineItem).filter_by(quotation_id=quote.id).all():
            db.add(InvoiceLineItem(invoice_id=invoice.id,description=line.service+(f" — {line.description}" if line.description else ""),quantity=line.quantity,unit_price=line.unit_price,gst_rate=line.gst_rate,line_total=line.line_total))
    if booth:
        db.add(BoothAuditLog(booth_id=booth.id,actor_id=actor.id,action="quotation_accepted_booking_created",details=json.dumps({"quotation":quote.quotation_number,"booking":booking.booking_code,"status":booking.status})))
    if money(invoice.balance_due) == 0:
        invoice.status = "Paid"
        client.workflow_stage = "Closed Client"
    else:
        set_client_stage(client,"Invoice","Finance / Payment")
    quote.status="Converted";quote.converted_at=datetime.utcnow();history(db,quote,actor,"Converted","Invoice generated after client acceptance")


def serialize(db,quote,detail=False):
    client=db.query(Client).filter_by(id=quote.client_id).first();exhibition=db.query(Exhibition).filter_by(id=quote.exhibition_id).first() if quote.exhibition_id else None;booth=db.query(Booth).filter_by(id=quote.booth_id).first() if quote.booth_id else None;executive=db.query(User).filter_by(id=quote.sales_executive_id).first() if quote.sales_executive_id else None
    request=db.query(DesignRequest).filter_by(id=quote.design_request_id).first() if quote.design_request_id else None;lead=db.query(Lead).filter_by(id=request.lead_id).first() if request and request.lead_id else None
    invoice=db.query(Invoice).filter_by(quotation_id=quote.id).first()
    result={"id":quote.id,"quote_number":quote.quotation_number,"client_id":quote.client_id,"client_code":client.client_code if client else None,"company_name":lead.company_name if lead else (client.company_name if client else "—"),"client":lead.company_name if lead else (client.company_name if client else "—"),"client_contact":client.contact_person if client and client.contact_person else (lead.contact_person if lead else None),"client_type":client.client_type if client else None,"client_email":client.email if client else None,"originating_lead_id":lead.lead_code if lead else None,"design_request_code":request.request_code if request else None,"exhibition_id":quote.exhibition_id,"exhibition":exhibition.name if exhibition else None,"booth_id":quote.booth_id,"booth":booth.booth_number if booth else None,"booth_details":quote.booth_details,"manpower_details":quote.manpower_details,"transportation_details":quote.transportation_details,"design_request_id":quote.design_request_id,"sales_executive":executive.name if executive else None,"issue_date":quote.issue_date or quote.issued_at.date(),"expiry_date":quote.expiry_date,"currency":quote.currency or "INR","subtotal":float(quote.subtotal or quote.amount or 0),"gst_amount":float(quote.gst_amount or 0),"discount":float(quote.discount or 0),"total_amount":float(quote.amount or 0),"notes":quote.notes,"status":quote.status,"revision_number":quote.revision_number or 1,"approved_at":quote.approved_at,"sent_at":quote.sent_at,"accepted_at":quote.accepted_at,"booth_booking_id":quote.booth_booking_id,"invoice_number":invoice.invoice_number if invoice else None,"invoice_status":invoice.status if invoice else None,"invoice_balance":float(invoice.balance_due or 0) if invoice else None,"client_stage":client.workflow_stage if client else None}
    if detail:
        result["line_items"]=[{"id":x.id,"service":x.service,"description":x.description,"quantity":float(x.quantity),"unit":x.unit,"unit_price":float(x.unit_price),"discount":float(x.discount),"gst_rate":float(x.gst_rate),"tax_amount":float(x.tax_amount),"line_total":float(x.line_total)} for x in db.query(QuotationLineItem).filter_by(quotation_id=quote.id).all()]
        result["revisions"]=[{"revision_number":x.revision_number,"created_at":x.created_at,"snapshot":json.loads(x.snapshot)} for x in db.query(QuotationRevision).filter_by(quotation_id=quote.id).order_by(QuotationRevision.revision_number.desc()).all()]
        result["history"]=[{"status":x.status,"comments":x.comments,"actor":x.actor.name,"created_at":x.created_at} for x in db.query(QuotationStatusHistory).filter_by(quotation_id=quote.id).order_by(QuotationStatusHistory.created_at.desc()).all()]
        result["deliveries"]=[{"recipient":x.recipient,"subject":x.subject,"status":x.delivery_status,"sent_at":x.sent_at} for x in db.query(QuotationDeliveryLog).filter_by(quotation_id=quote.id).order_by(QuotationDeliveryLog.sent_at.desc()).all()]
        result["attachments"]=[{"id":x.id,"name":x.original_name,"content_type":x.content_type,"size_bytes":x.size_bytes} for x in db.query(QuotationAttachment).filter_by(quotation_id=quote.id).order_by(QuotationAttachment.id).all()]
    return result


def replace_lines(db,quote,payload):
    rows,subtotal,tax,total=calculate(payload.line_items,payload.discount);db.query(QuotationLineItem).filter_by(quotation_id=quote.id).delete()
    for item,item_tax,line_total in rows: db.add(QuotationLineItem(quotation_id=quote.id,**item.model_dump(),tax_amount=item_tax,line_total=line_total))
    quote.subtotal=subtotal;quote.gst_amount=tax;quote.discount=money(payload.discount);quote.amount=total


def approved_design_document_ids(version):
    try:
        extras = [int(value) for value in json.loads(version.extra_document_ids or "[]")]
    except (TypeError, ValueError, json.JSONDecodeError):
        extras = []
    return [version.document_id, *[value for value in extras if value != version.document_id]]


def attach_approved_design(db, quote, request, user):
    """Snapshot the exact client-approved design files onto the quotation."""
    version = db.query(DesignVersion).filter_by(
        id=request.final_version_id, design_request_id=request.id, is_final=True, is_locked=True
    ).first()
    if not version:
        raise HTTPException(status_code=409, detail="The approved design files are not available for this Lead")
    sources = []
    for document_id in approved_design_document_ids(version):
        document = db.query(BusinessDocument).filter_by(id=document_id).first()
        belongs_to_request = bool(document and document.related_module == "Design Request" and document.related_record_id == request.id)
        if document and document.related_module == "Design Task":
            task = db.query(DesignTask).filter_by(id=document.related_record_id, design_request_id=request.id).first()
            belongs_to_request = bool(task)
        if not belongs_to_request:
            document = None
        file = db.query(DocumentVersion).filter_by(document_id=document_id, version_number=document.current_version if document else 1).first()
        if file:
            try:
                sources.append(resolve_document_version(db, file))
            except HTTPException:
                continue
    if not sources:
        raise HTTPException(status_code=409, detail="The approved design file is missing from document storage")

    # Create the new snapshot before removing an older quotation snapshot. This
    # keeps edits recoverable if the approved source file is missing or corrupt.
    old = db.query(QuotationAttachment).filter_by(quotation_id=quote.id).all()
    created = []
    for file in sources:
        suffix = Path(file.original_name).suffix.lower()
        stored = f"approved-design-{quote.id}-{uuid.uuid4().hex}{suffix}"
        copy_file("document_storage", file.stored_name, "quotation_uploads", stored, file.content_type)
        created.append(stored)
        db.add(QuotationAttachment(quotation_id=quote.id, original_name=file.original_name, stored_name=stored,
            content_type=file.content_type, size_bytes=file.size_bytes, uploaded_by=user.id))
    for attachment in old:
        db.delete(attachment)
        if attachment.stored_name not in created: delete_file("quotation_uploads", attachment.stored_name)


@router.get("/options")
def options(user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    clients=db.query(Client).filter_by(is_archived=False)
    if user.role.name=="Sales Executive": clients=clients.filter(Client.assigned_to==user.id)
    client_rows=[]
    for x in clients.order_by(Client.company_name).all():
        approved=db.query(DesignRequest).filter(DesignRequest.client_id==x.id,DesignRequest.approved_at.isnot(None)).order_by(DesignRequest.approved_at.desc()).first()
        client_rows.append({"id":x.id,"name":x.company_name,"email":x.email,"client_type":x.client_type,"design_approved":bool(approved),"design_request_id":approved.id if approved else None,"design_request_code":approved.request_code if approved else None,"design_exhibition_id":approved.exhibition_id if approved else None,"design_booth_number":approved.booth.booth_number if approved and approved.booth else None,"design_booth_details":f"Booth {approved.booth.booth_number} · Hall {approved.booth.hall_number} · {approved.booth.width} × {approved.booth.length} m" if approved and approved.booth else "As per approved design"})
    visible_client_ids={row["id"] for row in client_rows}
    approved_requests=db.query(DesignRequest).filter(DesignRequest.approved_at.isnot(None),DesignRequest.client_id.in_(visible_client_ids or {-1})).order_by(DesignRequest.approved_at.desc()).all()
    design_options=[]
    for request in approved_requests:
        version=db.query(DesignVersion).filter_by(id=request.final_version_id).first()
        files=[]
        if version:
            for document_id in approved_design_document_ids(version):
                document=db.query(BusinessDocument).filter_by(id=document_id).first()
                current=db.query(DocumentVersion).filter_by(document_id=document_id,version_number=document.current_version if document else 1).first()
                if current: files.append({"document_id":document_id,"filename":current.original_name,"content_type":current.content_type,"can_preview":current.extension in {".pdf",".jpg",".jpeg",".png"}})
        design_options.append({"id":request.id,"client_id":request.client_id,"code":request.request_code,"lead_id":request.lead.lead_code if request.lead else None,"company_name":request.lead.company_name if request.lead else request.client.company_name,"version_id":version.id if version else None,"files":files})
    return {"clients":client_rows,"design_requests":design_options,"exhibitions":[{"id":x.id,"name":x.name} for x in db.query(Exhibition).filter_by(is_archived=False).all()],"booths":[{"id":x.id,"number":x.booth_number,"exhibition_id":x.exhibition_id,"price":float(x.final_price),"status":x.booking_status,"client_id":x.assigned_client_id,"hall_number":x.hall_number,"width":float(x.width),"length":float(x.length),"area":float(x.area)} for x in db.query(Booth).filter(Booth.is_archived.is_(False)).all()],"services":SERVICES,"design_services":DESIGN_SERVICES}


@router.get("")
def list_quotes(status_filter:str|None=None,client_type:str|None=None,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    query=quote_query(db,user)
    if status_filter: query=query.filter(ClientQuotation.status==status_filter)
    if client_type:
        if client_type not in {"Design Client", "Booth Client"}: raise HTTPException(status_code=422,detail="Client type must be Design Client or Booth Client")
        query=query.join(Client,ClientQuotation.client_id==Client.id).filter(Client.client_type==client_type)
    return [serialize(db,x) for x in query.order_by(ClientQuotation.issued_at.desc()).all()]


@router.post("",status_code=status.HTTP_201_CREATED)
def create_quote(payload:QuotePayload,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    client=db.query(Client).filter_by(id=payload.client_id,assigned_to=user.id,is_archived=False).first()
    if not client: raise HTTPException(status_code=404,detail="Client not found")
    design_request=None
    if client.client_type == "Design Client":
        if payload.booth_id: raise HTTPException(status_code=422,detail="Design Client quotations are linked to the approved design, not a booth booking")
        if any(item.service not in DESIGN_SERVICES for item in payload.line_items): raise HTTPException(status_code=422,detail="Use the Design Quotation item list; enter manpower and transportation in their separate detail fields")
        if not payload.design_request_id: raise HTTPException(status_code=422,detail="Select the approved design for this quotation")
        design_request=db.query(DesignRequest).filter_by(id=payload.design_request_id,client_id=client.id).filter(DesignRequest.approved_at.isnot(None)).first()
        if not design_request: raise HTTPException(status_code=409,detail="The selected approved design does not belong to this client")
    else:
        if not payload.booth_id: raise HTTPException(status_code=422,detail="Select the Booth Client's reserved booth")
        booth=db.query(Booth).filter_by(id=payload.booth_id,assigned_client_id=client.id).first()
        if not booth: raise HTTPException(status_code=409,detail="The selected booth is not reserved for this Booth Client")
    quote=ClientQuotation(client_id=client.id,exhibition_id=None if design_request else payload.exhibition_id,booth_id=payload.booth_id,design_request_id=design_request.id if design_request else None,sales_executive_id=user.id,quotation_number="PENDING",status="Draft",issue_date=payload.issue_date,expiry_date=payload.expiry_date,currency=payload.currency,notes=payload.notes,booth_details=payload.booth_details,manpower_details=payload.manpower_details,transportation_details=payload.transportation_details,revision_number=1)
    db.add(quote);db.flush();quote.quotation_number=f"QT-{datetime.utcnow().year}-{quote.id:06d}";replace_lines(db,quote,payload)
    if design_request: attach_approved_design(db,quote,design_request,user)
    history(db,quote,user,"Draft","Quotation created");set_client_stage(client,"Quotation","Quotation Draft");sync_design_lead(db,quote,"Draft");db.commit();db.refresh(quote);return serialize(db,quote,True)


@router.get("/{quote_id}")
def detail(quote_id:int,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)): return serialize(db,get_quote(db,quote_id,user),True)


@router.patch("/{quote_id}")
@router.put("/{quote_id}", include_in_schema=False)
def update_quote(quote_id:int,payload:QuotePayload,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status not in {"Draft","Rejected"}: raise HTTPException(status_code=409,detail="Only Draft or Rejected quotations can be edited")
    client=db.query(Client).filter_by(id=payload.client_id,assigned_to=user.id,is_archived=False).first()
    if not client: raise HTTPException(status_code=404,detail="Client not found")
    if client.client_type=="Design Client":
        if any(item.service not in DESIGN_SERVICES for item in payload.line_items): raise HTTPException(status_code=422,detail="Use the Design Quotation item list; enter manpower and transportation in their separate detail fields")
        if not payload.design_request_id: raise HTTPException(status_code=422,detail="Select the approved design for this quotation")
        request=db.query(DesignRequest).filter_by(id=payload.design_request_id,client_id=client.id).filter(DesignRequest.approved_at.isnot(None)).first()
        if not request: raise HTTPException(status_code=409,detail="The selected approved design does not belong to this client")
        if payload.booth_id: raise HTTPException(status_code=422,detail="Design Client quotations cannot be linked to a booth")
        quote.design_request_id=request.id
        payload.exhibition_id=None
    else:
        booth=db.query(Booth).filter_by(id=payload.booth_id,assigned_client_id=client.id).first() if payload.booth_id else None
        if not booth: raise HTTPException(status_code=409,detail="Select the booth reserved for this Booth Client")
        quote.design_request_id=None
    db.add(QuotationRevision(quotation_id=quote.id,revision_number=quote.revision_number, snapshot=json.dumps(snapshot(db,quote),default=str),created_by=user.id));quote.revision_number+=1
    for key in ["client_id","exhibition_id","booth_id","booth_details","manpower_details","transportation_details","issue_date","expiry_date","currency","notes"]: setattr(quote,key,getattr(payload,key))
    replace_lines(db,quote,payload)
    if client.client_type=="Design Client": attach_approved_design(db,quote,request,user)
    quote.status="Draft";history(db,quote,user,"Draft",f"Revision {quote.revision_number} saved");sync_design_lead(db,quote,"Draft");db.commit();return serialize(db,quote,True)


@router.delete("/{quote_id}",status_code=status.HTTP_204_NO_CONTENT)
def delete_quote(quote_id:int,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status!="Draft": raise HTTPException(status_code=409,detail="Only Draft quotations can be deleted")
    attachments=db.query(QuotationAttachment).filter_by(quotation_id=quote.id).all()
    # A Draft may have generated preview attachments or abandoned delivery
    # records. Remove every dependent row before the quotation so the database
    # cannot reject an otherwise valid Draft deletion.
    db.query(QuotationResponseToken).filter_by(quotation_id=quote.id).delete(synchronize_session=False)
    db.query(QuotationDeliveryLog).filter_by(quotation_id=quote.id).delete(synchronize_session=False)
    db.query(QuotationLineItem).filter_by(quotation_id=quote.id).delete(synchronize_session=False)
    db.query(QuotationStatusHistory).filter_by(quotation_id=quote.id).delete(synchronize_session=False)
    db.query(QuotationRevision).filter_by(quotation_id=quote.id).delete(synchronize_session=False)
    db.query(QuotationAttachment).filter_by(quotation_id=quote.id).delete(synchronize_session=False)
    db.query(BoothBooking).filter_by(quotation_id=quote.id).update({BoothBooking.quotation_id:None},synchronize_session=False)
    db.query(Invoice).filter_by(quotation_id=quote.id).update({Invoice.quotation_id:None},synchronize_session=False)
    db.delete(quote);db.commit()
    for attachment in attachments:
        delete_file("quotation_uploads",attachment.stored_name)


@router.post("/{quote_id}/attachments",status_code=status.HTTP_201_CREATED)
async def upload_attachment(quote_id:int,attachment:UploadFile=File(...),user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    client=db.query(Client).filter_by(id=quote.client_id).first()
    if not client or client.client_type!="Design Client": raise HTTPException(409,"Design files can only be attached to Design Quotations")
    if quote.status not in {"Draft","Rejected"}: raise HTTPException(409,"Attachments can only be changed while the quotation is editable")
    if attachment.content_type not in DESIGN_FILE_TYPES: raise HTTPException(415,"Upload a PDF, JPG, PNG, or WebP design")
    content=await attachment.read()
    if not content or len(content)>15*1024*1024: raise HTTPException(413,"Design attachment must be between 1 byte and 15 MB")
    suffix=Path(attachment.filename or "design.pdf").suffix.lower();stored=f"{uuid.uuid4().hex}{suffix}";write_bytes("quotation_uploads",stored,content,attachment.content_type)
    row=QuotationAttachment(quotation_id=quote.id,original_name=Path(attachment.filename or "design").name,stored_name=stored,content_type=attachment.content_type,size_bytes=len(content),uploaded_by=user.id)
    db.add(row);db.commit();db.refresh(row);return {"id":row.id,"name":row.original_name,"content_type":row.content_type,"size_bytes":row.size_bytes}


@router.get("/{quote_id}/attachments/{attachment_id}")
def attachment_file(quote_id:int,attachment_id:int,download:bool=False,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    get_quote(db,quote_id,user);row=db.query(QuotationAttachment).filter_by(id=attachment_id,quotation_id=quote_id).first()
    if not row: raise HTTPException(404,"Quotation design attachment not found")
    return file_response("quotation_uploads",row.stored_name,row.content_type,row.original_name,inline=not download)


@router.post("/{quote_id}/duplicate",status_code=status.HTTP_201_CREATED)
def duplicate_quote(quote_id:int,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    source=get_quote(db,quote_id,user);data=snapshot(db,source);payload=QuotePayload(client_id=source.client_id,design_request_id=source.design_request_id,exhibition_id=source.exhibition_id,booth_id=source.booth_id,booth_details=source.booth_details,manpower_details=source.manpower_details,transportation_details=source.transportation_details,issue_date=date.today(),expiry_date=max(date.today().fromordinal(date.today().toordinal()+1),source.expiry_date or date.today().fromordinal(date.today().toordinal()+7)),currency=source.currency,discount=source.discount,notes=f"Duplicate of {source.quotation_number}",line_items=[LinePayload(**{k:item[k] for k in ["service","description","quantity","unit","unit_price","discount","gst_rate"]}) for item in data["line_items"]]);return create_quote(payload,user,db)


@router.post("/{quote_id}/submit")
def submit(quote_id:int,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status not in {"Draft","Rejected"}: raise HTTPException(status_code=409,detail="Quotation cannot be submitted from its current status")
    if money(quote.amount) <= 0: raise HTTPException(status_code=422,detail="Quotation total must be greater than zero before manager approval")
    quote.status="Pending Approval";history(db,quote,user,quote.status);sync_design_lead(db,quote,quote.status)
    client=db.query(Client).filter_by(id=quote.client_id).first()
    if client: set_client_stage(client,"Quotation","Manager Approval")
    notify_managers(db,client.company_name if client else "Client",f"Quotation {quote.quotation_number}","Quotation",quote.id,"/quotations",f"quotation-approval:{quote.id}:{quote.revision_number}")
    db.commit();return serialize(db,quote)


@router.post("/{quote_id}/approve")
def approve(quote_id:int,payload:DecisionPayload,user:User=Depends(require_role(["Sales Manager","Administrator"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status!="Pending Approval": raise HTTPException(status_code=409,detail="Only Pending Approval quotations can be approved")
    quote.status="Approved";quote.approved_by=user.id;quote.approved_at=datetime.utcnow();history(db,quote,user,"Approved",payload.comments);sync_design_lead(db,quote,"Approved")
    client=db.query(Client).filter_by(id=quote.client_id).first()
    if client: set_client_stage(client,"Quotation","Quotation Approved")
    create_notification(db, quote.sales_executive_id, "Quotation Approved", f"Quotation approved: {quote.quotation_number}",
                        f"{user.name} approved the quotation. It is ready to send to the client.", "Quotation", quote.id,
                        "/quotations", f"quotation-approved:{quote.id}")
    db.commit();return serialize(db,quote)


@router.post("/{quote_id}/reject")
def reject(quote_id:int,payload:DecisionPayload,user:User=Depends(require_role(["Sales Manager","Administrator"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status!="Pending Approval": raise HTTPException(status_code=409,detail="Only Pending Approval quotations can be rejected")
    if not payload.comments: raise HTTPException(status_code=422,detail="Rejection reason is required")
    quote.status="Rejected";quote.rejected_at=datetime.utcnow();history(db,quote,user,"Rejected",payload.comments);sync_design_lead(db,quote,"Rejected")
    client=db.query(Client).filter_by(id=quote.client_id).first()
    if client: set_client_stage(client,"Quotation","Quotation Revision")
    db.commit();return serialize(db,quote)


@router.post("/{quote_id}/send")
def send_quote(quote_id:int,payload:DeliveryPayload,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status!="Approved": raise HTTPException(status_code=409,detail="Only Approved quotations can be sent")
    client=db.query(Client).filter_by(id=quote.client_id).first();recipient=client.email if client else None
    if not recipient: raise HTTPException(status_code=422,detail="The client does not have a registered email address")
    raw_token=secrets.token_urlsafe(32);token_hash=hashlib.sha256(raw_token.encode()).hexdigest()
    try: response_url=external_action_url(f"api/quotation-response/{raw_token}")
    except RuntimeError as exc: raise HTTPException(status_code=503,detail=str(exc)) from exc
    token=QuotationResponseToken(quotation_id=quote.id,token_hash=token_hash,recipient=recipient,expires_at=datetime.combine(quote.expiry_date,datetime.max.time()))
    db.add(token);db.flush()
    try: send_email(db,recipient,payload.subject,payload.message,pdf_bytes(db,quote),f"{quote.quotation_number}.pdf",response_url)
    except Exception as exc:
        db.rollback();db.add(QuotationDeliveryLog(quotation_id=quote.id,recipient=recipient,subject=payload.subject,message=payload.message,delivery_status=f"Failed: {str(exc)[:120]}",sent_by=user.id));db.commit()
        raise HTTPException(status_code=502,detail=f"Email delivery failed: {exc}")
    db.add(QuotationDeliveryLog(quotation_id=quote.id,recipient=recipient,subject=payload.subject,message=payload.message,delivery_status="Delivered via SMTP",sent_by=user.id));quote.status="Sent";quote.sent_at=datetime.utcnow();history(db,quote,user,"Sent",f"Email delivered to registered address {recipient}");sync_design_lead(db,quote,"Sent")
    set_client_stage(client,"Quotation","Quotation Sent")
    db.commit();return serialize(db,quote)


@router.post("/{quote_id}/negotiate")
def negotiate(quote_id:int,payload:NegotiationPayload,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status!="Sent": raise HTTPException(status_code=409,detail="Negotiation starts after the quotation is sent")
    details=[f"Discussion: {payload.summary.strip()}"]
    if payload.agreed_terms and payload.agreed_terms.strip(): details.append(f"Agreed terms: {payload.agreed_terms.strip()}")
    if payload.next_follow_up: details.append(f"Next follow-up: {payload.next_follow_up.isoformat()}")
    quote.status="Negotiation";history(db,quote,user,"Negotiation"," | ".join(details));sync_design_lead(db,quote,"Negotiation")
    client=db.query(Client).filter_by(id=quote.client_id).first()
    if client: client.workflow_stage="Negotiation"
    db.commit();return serialize(db,quote)


@router.post("/{quote_id}/accept")
def accept(quote_id:int,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status not in {"Sent","Negotiation"}: raise HTTPException(status_code=409,detail="Only Sent or Negotiation quotations can be accepted")
    if not quote.expiry_date or quote.expiry_date<date.today(): quote.status="Expired";history(db,quote,user,"Expired");db.commit();raise HTTPException(status_code=409,detail="Expired quotations cannot be accepted")
    quote.status="Accepted";quote.accepted_at=datetime.utcnow();history(db,quote,user,"Accepted");sync_design_lead(db,quote,"Accepted");convert_accepted_quote(db,quote,user);db.commit();return serialize(db,quote,True)


def response_token(db,raw_token):
    token=db.query(QuotationResponseToken).filter_by(token_hash=hashlib.sha256(raw_token.encode()).hexdigest()).first()
    if not token: raise HTTPException(status_code=404,detail="Response link not found")
    return token


@public_router.get("/{raw_token}",response_class=HTMLResponse)
def response_page(raw_token:str,db:Session=Depends(get_db)):
    token=response_token(db,raw_token);quote=db.query(ClientQuotation).filter_by(id=token.quotation_id).first();client=db.query(Client).filter_by(id=quote.client_id).first()
    disabled=token.used_at is not None or token.expires_at<datetime.utcnow() or quote.status not in {"Sent","Negotiation"}
    state=f"This quotation was {token.decision.lower()}." if token.decision else ("This response link has expired or is no longer active." if disabled else "Please accept or reject this quotation.")
    buttons="" if disabled else f'<form method="post" action="/api/quotation-response/{raw_token}/accept"><button class="accept">Accept quotation</button></form><form method="post" action="/api/quotation-response/{raw_token}/reject"><textarea name="comments" placeholder="Optional rejection reason"></textarea><button class="reject">Reject quotation</button></form>'
    return HTMLResponse(f'''<!doctype html><html><head><meta name="viewport" content="width=device-width"><title>{quote.quotation_number}</title><style>body{{font-family:system-ui;background:#f4f7fb;color:#17233a;padding:40px}}main{{max-width:680px;margin:auto;background:white;padding:32px;border-radius:14px;box-shadow:0 10px 30px #0f172a18}}h1{{margin:0 0 8px}}.meta{{color:#64748b}}.total{{font-size:28px;font-weight:800;margin:28px 0}}form{{margin:12px 0}}button{{border:0;border-radius:8px;padding:12px 18px;color:white;font-weight:700;cursor:pointer}}.accept{{background:#16a34a}}.reject{{background:#dc2626}}textarea{{display:block;width:100%;box-sizing:border-box;padding:10px;margin-bottom:8px;border:1px solid #cbd5e1;border-radius:7px}}</style></head><body><main><p class="meta">GLOBESCTIVE EXHIBITION</p><h1>{quote.quotation_number}</h1><p>{client.company_name if client else ''}</p><p class="total">{quote.currency} {float(quote.amount):,.2f}</p><p>{state}</p>{buttons}</main></body></html>''')


@public_router.post("/{raw_token}/{decision}",response_class=HTMLResponse)
def client_decision(raw_token:str,decision:str,comments:str|None=Form(None),db:Session=Depends(get_db)):
    if decision not in {"accept","reject"}: raise HTTPException(status_code=404,detail="Unknown decision")
    token=response_token(db,raw_token);quote=db.query(ClientQuotation).filter_by(id=token.quotation_id).first();actor=db.query(User).filter_by(id=quote.sales_executive_id).first()
    if token.used_at or quote.status not in {"Sent","Negotiation"}: raise HTTPException(status_code=409,detail="This quotation has already been answered")
    if token.expires_at<datetime.utcnow() or not quote.expiry_date or quote.expiry_date<date.today(): quote.status="Expired";history(db,quote,actor,"Expired","Client response link expired");db.commit();raise HTTPException(status_code=409,detail="This quotation has expired")
    token.used_at=datetime.utcnow();token.decision=decision.title()
    if decision=="reject": quote.status="Rejected";quote.rejected_at=datetime.utcnow();history(db,quote,actor,"Rejected",f"Client rejected quotation{': '+comments if comments else ''}");sync_design_lead(db,quote,"Rejected")
    else: quote.status="Accepted";quote.accepted_at=datetime.utcnow();history(db,quote,actor,"Accepted","Accepted by client through secure email link");sync_design_lead(db,quote,"Accepted");convert_accepted_quote(db,quote,actor)
    db.commit();return HTMLResponse(f"<html><body style='font-family:system-ui;text-align:center;padding:60px'><h1>Quotation {token.decision}</h1><p>{quote.quotation_number} is now <strong>{quote.status}</strong>.</p><p>You may close this page.</p></body></html>")


def pdf_bytes(db,quote):
    data=serialize(db,quote,True);lines=["GLOBESCTIVE EXHIBITION","PROFESSIONAL QUOTATION",f"Quotation No.: {data['quote_number']}  Revision: {data['revision_number']}",f"Company: {data['company_name']}",f"Client: {data['client_contact'] or '-'}  Client ID: {data['client_code'] or '-'}"]
    if data["client_type"]=="Design Client": lines += [f"Design Lead: {data['originating_lead_id'] or '-'}  Approved Design: {data['design_request_code'] or '-'}",f"Design details: {data['booth_details'] or '-'}"]
    else: lines.append(f"Exhibition: {data['exhibition'] or '-'}  Booth: {data['booth_details'] or data['booth'] or '-'}")
    lines += [f"Manpower: {data['manpower_details'] or '-'}",f"Transportation: {data['transportation_details'] or '-'}",f"Issue: {data['issue_date']}  Expiry: {data['expiry_date']}",""]
    for item in data["line_items"]: lines.append(f"{item['service']} | {item['quantity']} {item['unit']} x {item['unit_price']:.2f} | {item['line_total']:.2f}")
    lines += ["",f"Subtotal: {data['subtotal']:.2f}",f"GST: {data['gst_amount']:.2f}",f"Discount: {data['discount']:.2f}",f"TOTAL {data['currency']}: {data['total_amount']:.2f}",f"Notes: {data['notes'] or '-'}"]
    content="BT /F1 11 Tf 50 790 Td 14 TL "+" ".join(f"({str(line).replace('\\','\\\\').replace('(','\\(').replace(')','\\)')}) Tj T*" for line in lines)+" ET";objects=["<< /Type /Catalog /Pages 2 0 R >>","<< /Type /Pages /Kids [3 0 R] /Count 1 >>","<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",f"<< /Length {len(content.encode())} >>\nstream\n{content}\nendstream","<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    output=bytearray(b"%PDF-1.4\n");offsets=[]
    for index,obj in enumerate(objects,1): offsets.append(len(output));output.extend(f"{index} 0 obj\n{obj}\nendobj\n".encode())
    xref=len(output);output.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets: output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(f"trailer << /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode());return bytes(output)


@router.get("/{quote_id}/pdf")
def pdf(quote_id:int,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user);return StreamingResponse(BytesIO(pdf_bytes(db,quote)),media_type="application/pdf",headers={"Content-Disposition":f'attachment; filename="{quote.quotation_number}.pdf"'})


@router.get("/{quote_id}/print")
def print_pdf(quote_id:int,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user);return StreamingResponse(BytesIO(pdf_bytes(db,quote)),media_type="application/pdf",headers={"Content-Disposition":f'inline; filename="{quote.quotation_number}.pdf"'})
