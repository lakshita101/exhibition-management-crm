import json
import hashlib
import os
import secrets
import smtplib
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from email.message import EmailMessage
from io import BytesIO

from fastapi import APIRouter, Depends, Form, HTTPException, status
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, EmailStr, Field, model_validator
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_role
from app.models import (Booth, BoothAuditLog, BoothBooking, Client, ClientQuotation, Exhibition, Invoice,
                        InvoiceLineItem, QuotationDeliveryLog, QuotationLineItem, QuotationRevision,
                        QuotationResponseToken, QuotationStatusHistory, User)
from app.routers.notifications import create_notification, notify_managers

router = APIRouter(prefix="/api/quotations", tags=["Quotation Management"])
public_router = APIRouter(prefix="/api/quotation-response", tags=["Quotation Client Response"])
ROLES = ["Sales Executive", "Sales Manager", "Administrator"]
SERVICES = ["Booth Rental", "Fabrication", "Graphics", "Furniture", "Lighting", "Electricity", "Internet", "Cleaning", "Security", "Logistics", "Additional Services"]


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
    exhibition_id: int | None = None
    booth_id: int | None = None
    issue_date: date
    expiry_date: date
    currency: str = "INR"
    discount: Decimal = Field(default=0, ge=0)
    notes: str | None = None
    line_items: list[LinePayload] = Field(min_length=1)

    @model_validator(mode="after")
    def valid_expiry(self):
        if self.expiry_date <= self.issue_date: raise ValueError("Expiry date must be after issue date")
        return self


class DecisionPayload(BaseModel):
    comments: str | None = None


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
        if item.service not in SERVICES: raise HTTPException(status_code=422,detail=f"Invalid service: {item.service}")
        base=money(item.quantity*item.unit_price)
        if item.discount>base: raise HTTPException(status_code=422,detail="Line-item discount cannot exceed its subtotal")
        item_tax=money((base-item.discount)*item.gst_rate/Decimal(100));line_total=money(base-item.discount+item_tax)
        rows.append((item,item_tax,line_total));subtotal+=base;tax+=item_tax
    if quote_discount>subtotal: raise HTTPException(status_code=422,detail="Quotation discount cannot exceed subtotal")
    return rows,money(subtotal),money(tax),money(subtotal+tax-quote_discount)


def snapshot(db,quote):
    lines=db.query(QuotationLineItem).filter_by(quotation_id=quote.id).all()
    return {"quote_number":quote.quotation_number,"status":quote.status,"revision":quote.revision_number,"client_id":quote.client_id,"exhibition_id":quote.exhibition_id,"booth_id":quote.booth_id,"issue_date":str(quote.issue_date),"expiry_date":str(quote.expiry_date),"currency":quote.currency,"subtotal":str(quote.subtotal),"gst_amount":str(quote.gst_amount),"discount":str(quote.discount),"amount":str(quote.amount),"notes":quote.notes,"line_items":[{"service":x.service,"description":x.description,"quantity":str(x.quantity),"unit":x.unit,"unit_price":str(x.unit_price),"discount":str(x.discount),"gst_rate":str(x.gst_rate),"tax_amount":str(x.tax_amount),"line_total":str(x.line_total)} for x in lines]}


def history(db,quote,user,status_value,comments=None): db.add(QuotationStatusHistory(quotation_id=quote.id,actor_id=user.id,status=status_value,comments=comments))


def send_email(recipient, subject, message, attachment, filename, response_url):
    host=os.getenv("SMTP_HOST"); port=int(os.getenv("SMTP_PORT","587")); username=os.getenv("SMTP_USERNAME"); password=os.getenv("SMTP_PASSWORD")
    sender=os.getenv("SMTP_FROM_EMAIL") or username; use_tls=os.getenv("SMTP_USE_TLS","true").lower() in {"1","true","yes"}; use_ssl=os.getenv("SMTP_USE_SSL","false").lower() in {"1","true","yes"}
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
    if not quote.booth_id: raise HTTPException(status_code=409,detail="A booth is required to create a booking")
    booth=db.query(Booth).filter_by(id=quote.booth_id).first()
    if not booth: raise HTTPException(status_code=404,detail="The selected booth no longer exists")
    booking=db.query(BoothBooking).filter_by(id=quote.booth_booking_id).first() if quote.booth_booking_id else None
    if not booking:
        booking=db.query(BoothBooking).filter(BoothBooking.booth_id==booth.id,BoothBooking.client_id==quote.client_id,BoothBooking.status.in_(["Reserved","Payment Pending","Booked","Confirmed","Occupied"])).order_by(BoothBooking.id.desc()).first()
    if booking:
        if booking.client_id!=quote.client_id or booking.booth_id!=booth.id: raise HTTPException(status_code=409,detail="The linked booth reservation belongs to a different client")
        quote.booth_booking_id=booking.id;booking.quotation_id=quote.id
        if booking.status == "Reserved": booking.status="Booked"
        if booth.booking_status == "Reserved": booth.booking_status="Booked"
        if booth.availability_status=="Available": booth.availability_status="Reserved"
    else:
        if booth.booking_status!="Available" or booth.availability_status!="Available":
            owner="another client" if booth.assigned_client_id and booth.assigned_client_id!=quote.client_id else "an active booking"
            raise HTTPException(status_code=409,detail=f"The selected booth is reserved by {owner}")
        changed=db.query(Booth).filter(Booth.id==booth.id,Booth.booking_status=="Available",Booth.availability_status=="Available").update({Booth.booking_status:"Booked",Booth.availability_status:"Reserved",Booth.assigned_client_id:quote.client_id,Booth.sales_executive_id:quote.sales_executive_id},synchronize_session=False)
        if changed!=1: db.rollback();raise HTTPException(status_code=409,detail="The selected booth was reserved by another user")
        booking=BoothBooking(booth_id=booth.id,client_id=quote.client_id,sales_executive_id=quote.sales_executive_id,status="Booked",total_price=quote.subtotal,gst_amount=quote.gst_amount,discount=quote.discount,final_price=quote.amount);db.add(booking);db.flush();booking.booking_code=f"BOOTH-BOOK-{booking.id:06d}";quote.booth_booking_id=booking.id;booking.quotation_id=quote.id
    invoice=db.query(Invoice).filter((Invoice.id==booking.invoice_id) | (Invoice.quotation_id==quote.id)).first()
    if not invoice:
        invoice=Invoice(invoice_number="PENDING",client_id=quote.client_id,quotation_id=quote.id,exhibition=db.query(Exhibition).filter_by(id=quote.exhibition_id).first().name if quote.exhibition_id else None,amount=quote.amount,subtotal=quote.subtotal,gst_amount=quote.gst_amount,discount=quote.discount,balance_due=quote.amount,paid_amount=0,currency=quote.currency,status="Generated",invoice_date=date.today(),due_date=date.today().fromordinal(date.today().toordinal()+7),issued_at=datetime.utcnow(),generated_at=datetime.utcnow(),booth_booking_id=booking.id);db.add(invoice);db.flush();invoice.invoice_number=f"INV-{datetime.utcnow().year}-{invoice.id:06d}";booking.invoice_id=invoice.id
        for line in db.query(QuotationLineItem).filter_by(quotation_id=quote.id).all(): db.add(InvoiceLineItem(invoice_id=invoice.id,description=line.service+(f" — {line.description}" if line.description else ""),quantity=line.quantity,unit_price=line.unit_price,gst_rate=line.gst_rate,line_total=line.line_total))
    else:
        invoice.quotation_id=quote.id;invoice.booth_booking_id=booking.id
        invoice.subtotal=quote.subtotal;invoice.gst_amount=quote.gst_amount;invoice.discount=quote.discount
        invoice.amount=quote.amount;invoice.balance_due=money(quote.amount)-money(invoice.paid_amount);invoice.currency=quote.currency
        if invoice.status in {"Pending", "Draft"}:
            invoice.status="Generated";invoice.generated_at=invoice.generated_at or datetime.utcnow();invoice.invoice_date=invoice.invoice_date or date.today();invoice.due_date=invoice.due_date or date.today().fromordinal(date.today().toordinal()+7)
        if not db.query(InvoiceLineItem).filter_by(invoice_id=invoice.id).first():
            for line in db.query(QuotationLineItem).filter_by(quotation_id=quote.id).all():
                db.add(InvoiceLineItem(invoice_id=invoice.id,description=line.service+(f" — {line.description}" if line.description else ""),quantity=line.quantity,unit_price=line.unit_price,gst_rate=line.gst_rate,line_total=line.line_total))
    db.add(BoothAuditLog(
        booth_id=booth.id,
        actor_id=actor.id,
        action="quotation_accepted_booking_created",
        details=json.dumps({"quotation": quote.quotation_number, "booking": booking.booking_code, "status": booking.status}),
    ))
    quote.status="Converted";quote.converted_at=datetime.utcnow();history(db,quote,actor,"Converted","Booking and invoice generated")


def serialize(db,quote,detail=False):
    client=db.query(Client).filter_by(id=quote.client_id).first();exhibition=db.query(Exhibition).filter_by(id=quote.exhibition_id).first() if quote.exhibition_id else None;booth=db.query(Booth).filter_by(id=quote.booth_id).first() if quote.booth_id else None;executive=db.query(User).filter_by(id=quote.sales_executive_id).first() if quote.sales_executive_id else None
    result={"id":quote.id,"quote_number":quote.quotation_number,"client_id":quote.client_id,"client":client.company_name if client else "—","client_email":client.email if client else None,"exhibition_id":quote.exhibition_id,"exhibition":exhibition.name if exhibition else None,"booth_id":quote.booth_id,"booth":booth.booth_number if booth else None,"sales_executive":executive.name if executive else None,"issue_date":quote.issue_date or quote.issued_at.date(),"expiry_date":quote.expiry_date,"currency":quote.currency or "INR","subtotal":float(quote.subtotal or quote.amount or 0),"gst_amount":float(quote.gst_amount or 0),"discount":float(quote.discount or 0),"total_amount":float(quote.amount or 0),"notes":quote.notes,"status":quote.status,"revision_number":quote.revision_number or 1,"approved_at":quote.approved_at,"sent_at":quote.sent_at,"accepted_at":quote.accepted_at,"booth_booking_id":quote.booth_booking_id}
    if detail:
        result["line_items"]=[{"id":x.id,"service":x.service,"description":x.description,"quantity":float(x.quantity),"unit":x.unit,"unit_price":float(x.unit_price),"discount":float(x.discount),"gst_rate":float(x.gst_rate),"tax_amount":float(x.tax_amount),"line_total":float(x.line_total)} for x in db.query(QuotationLineItem).filter_by(quotation_id=quote.id).all()]
        result["revisions"]=[{"revision_number":x.revision_number,"created_at":x.created_at,"snapshot":json.loads(x.snapshot)} for x in db.query(QuotationRevision).filter_by(quotation_id=quote.id).order_by(QuotationRevision.revision_number.desc()).all()]
        result["history"]=[{"status":x.status,"comments":x.comments,"actor":x.actor.name,"created_at":x.created_at} for x in db.query(QuotationStatusHistory).filter_by(quotation_id=quote.id).order_by(QuotationStatusHistory.created_at.desc()).all()]
        result["deliveries"]=[{"recipient":x.recipient,"subject":x.subject,"status":x.delivery_status,"sent_at":x.sent_at} for x in db.query(QuotationDeliveryLog).filter_by(quotation_id=quote.id).order_by(QuotationDeliveryLog.sent_at.desc()).all()]
    return result


def replace_lines(db,quote,payload):
    rows,subtotal,tax,total=calculate(payload.line_items,payload.discount);db.query(QuotationLineItem).filter_by(quotation_id=quote.id).delete()
    for item,item_tax,line_total in rows: db.add(QuotationLineItem(quotation_id=quote.id,**item.model_dump(),tax_amount=item_tax,line_total=line_total))
    quote.subtotal=subtotal;quote.gst_amount=tax;quote.discount=money(payload.discount);quote.amount=total


@router.get("/options")
def options(user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    clients=db.query(Client).filter_by(is_archived=False)
    if user.role.name=="Sales Executive": clients=clients.filter(Client.assigned_to==user.id)
    return {"clients":[{"id":x.id,"name":x.company_name,"email":x.email} for x in clients.order_by(Client.company_name).all()],"exhibitions":[{"id":x.id,"name":x.name} for x in db.query(Exhibition).filter_by(is_archived=False).all()],"booths":[{"id":x.id,"number":x.booth_number,"exhibition_id":x.exhibition_id,"price":float(x.final_price),"status":x.booking_status} for x in db.query(Booth).filter(Booth.is_archived.is_(False)).all()],"services":SERVICES}


@router.get("")
def list_quotes(status_filter:str|None=None,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    query=quote_query(db,user)
    if status_filter: query=query.filter(ClientQuotation.status==status_filter)
    return [serialize(db,x) for x in query.order_by(ClientQuotation.issued_at.desc()).all()]


@router.post("",status_code=status.HTTP_201_CREATED)
def create_quote(payload:QuotePayload,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    client=db.query(Client).filter_by(id=payload.client_id,assigned_to=user.id,is_archived=False).first()
    if not client: raise HTTPException(status_code=404,detail="Client not found")
    if payload.booth_id and not db.query(Booth).filter_by(id=payload.booth_id).first(): raise HTTPException(status_code=404,detail="Booth not found")
    quote=ClientQuotation(client_id=client.id,exhibition_id=payload.exhibition_id,booth_id=payload.booth_id,sales_executive_id=user.id,quotation_number="PENDING",status="Draft",issue_date=payload.issue_date,expiry_date=payload.expiry_date,currency=payload.currency,notes=payload.notes,revision_number=1)
    db.add(quote);db.flush();quote.quotation_number=f"QT-{datetime.utcnow().year}-{quote.id:06d}";replace_lines(db,quote,payload);history(db,quote,user,"Draft","Quotation created");db.commit();db.refresh(quote);return serialize(db,quote,True)


@router.get("/{quote_id}")
def detail(quote_id:int,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)): return serialize(db,get_quote(db,quote_id,user),True)


@router.patch("/{quote_id}")
@router.put("/{quote_id}", include_in_schema=False)
def update_quote(quote_id:int,payload:QuotePayload,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status not in {"Draft","Rejected"}: raise HTTPException(status_code=409,detail="Only Draft or Rejected quotations can be edited")
    db.add(QuotationRevision(quotation_id=quote.id,revision_number=quote.revision_number, snapshot=json.dumps(snapshot(db,quote),default=str),created_by=user.id));quote.revision_number+=1
    for key in ["client_id","exhibition_id","booth_id","issue_date","expiry_date","currency","notes"]: setattr(quote,key,getattr(payload,key))
    replace_lines(db,quote,payload);quote.status="Draft";history(db,quote,user,"Draft",f"Revision {quote.revision_number} saved");db.commit();return serialize(db,quote,True)


@router.delete("/{quote_id}",status_code=status.HTTP_204_NO_CONTENT)
def delete_quote(quote_id:int,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status!="Draft": raise HTTPException(status_code=409,detail="Only Draft quotations can be deleted")
    db.query(QuotationLineItem).filter_by(quotation_id=quote.id).delete();db.query(QuotationStatusHistory).filter_by(quotation_id=quote.id).delete();db.query(QuotationRevision).filter_by(quotation_id=quote.id).delete();db.delete(quote);db.commit()


@router.post("/{quote_id}/duplicate",status_code=status.HTTP_201_CREATED)
def duplicate_quote(quote_id:int,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    source=get_quote(db,quote_id,user);data=snapshot(db,source);payload=QuotePayload(client_id=source.client_id,exhibition_id=source.exhibition_id,booth_id=source.booth_id,issue_date=date.today(),expiry_date=max(date.today().fromordinal(date.today().toordinal()+1),source.expiry_date or date.today().fromordinal(date.today().toordinal()+7)),currency=source.currency,discount=source.discount,notes=f"Duplicate of {source.quotation_number}",line_items=[LinePayload(**{k:item[k] for k in ["service","description","quantity","unit","unit_price","discount","gst_rate"]}) for item in data["line_items"]]);return create_quote(payload,user,db)


@router.post("/{quote_id}/submit")
def submit(quote_id:int,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status not in {"Draft","Rejected"}: raise HTTPException(status_code=409,detail="Quotation cannot be submitted from its current status")
    quote.status="Pending Approval";history(db,quote,user,quote.status)
    client=db.query(Client).filter_by(id=quote.client_id).first()
    notify_managers(db,client.company_name if client else "Client",f"Quotation {quote.quotation_number}","Quotation",quote.id,"/quotations",f"quotation-approval:{quote.id}:{quote.revision_number}")
    db.commit();return serialize(db,quote)


@router.post("/{quote_id}/approve")
def approve(quote_id:int,payload:DecisionPayload,user:User=Depends(require_role(["Sales Manager","Administrator"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status!="Pending Approval": raise HTTPException(status_code=409,detail="Only Pending Approval quotations can be approved")
    quote.status="Approved";quote.approved_by=user.id;quote.approved_at=datetime.utcnow();history(db,quote,user,"Approved",payload.comments)
    create_notification(db, quote.sales_executive_id, "Quotation Approved", f"Quotation approved: {quote.quotation_number}",
                        f"{user.name} approved the quotation. It is ready to send to the client.", "Quotation", quote.id,
                        "/quotations", f"quotation-approved:{quote.id}")
    db.commit();return serialize(db,quote)


@router.post("/{quote_id}/reject")
def reject(quote_id:int,payload:DecisionPayload,user:User=Depends(require_role(["Sales Manager","Administrator"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status!="Pending Approval": raise HTTPException(status_code=409,detail="Only Pending Approval quotations can be rejected")
    if not payload.comments: raise HTTPException(status_code=422,detail="Rejection reason is required")
    quote.status="Rejected";quote.rejected_at=datetime.utcnow();history(db,quote,user,"Rejected",payload.comments);db.commit();return serialize(db,quote)


@router.post("/{quote_id}/send")
def send_quote(quote_id:int,payload:DeliveryPayload,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status!="Approved": raise HTTPException(status_code=409,detail="Only Approved quotations can be sent")
    client=db.query(Client).filter_by(id=quote.client_id).first();recipient=client.email if client else None
    if not recipient: raise HTTPException(status_code=422,detail="The client does not have a registered email address")
    raw_token=secrets.token_urlsafe(32);token_hash=hashlib.sha256(raw_token.encode()).hexdigest();public_base=os.getenv("PUBLIC_API_URL","http://localhost:8000").rstrip("/");response_url=f"{public_base}/api/quotation-response/{raw_token}"
    token=QuotationResponseToken(quotation_id=quote.id,token_hash=token_hash,recipient=recipient,expires_at=datetime.combine(quote.expiry_date,datetime.max.time()))
    db.add(token);db.flush()
    try: send_email(recipient,payload.subject,payload.message,pdf_bytes(db,quote),f"{quote.quotation_number}.pdf",response_url)
    except Exception as exc:
        db.rollback();db.add(QuotationDeliveryLog(quotation_id=quote.id,recipient=recipient,subject=payload.subject,message=payload.message,delivery_status=f"Failed: {str(exc)[:120]}",sent_by=user.id));db.commit()
        raise HTTPException(status_code=502,detail=f"Email delivery failed: {exc}")
    db.add(QuotationDeliveryLog(quotation_id=quote.id,recipient=recipient,subject=payload.subject,message=payload.message,delivery_status="Delivered via SMTP",sent_by=user.id));quote.status="Sent";quote.sent_at=datetime.utcnow();history(db,quote,user,"Sent",f"Email delivered to registered address {recipient}");db.commit();return serialize(db,quote)


@router.post("/{quote_id}/accept")
def accept(quote_id:int,user:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    quote=get_quote(db,quote_id,user)
    if quote.status!="Sent": raise HTTPException(status_code=409,detail="Only Sent quotations can be accepted")
    if not quote.expiry_date or quote.expiry_date<date.today(): quote.status="Expired";history(db,quote,user,"Expired");db.commit();raise HTTPException(status_code=409,detail="Expired quotations cannot be accepted")
    quote.status="Accepted";quote.accepted_at=datetime.utcnow();history(db,quote,user,"Accepted");convert_accepted_quote(db,quote,user);db.commit();return serialize(db,quote,True)


def response_token(db,raw_token):
    token=db.query(QuotationResponseToken).filter_by(token_hash=hashlib.sha256(raw_token.encode()).hexdigest()).first()
    if not token: raise HTTPException(status_code=404,detail="Response link not found")
    return token


@public_router.get("/{raw_token}",response_class=HTMLResponse)
def response_page(raw_token:str,db:Session=Depends(get_db)):
    token=response_token(db,raw_token);quote=db.query(ClientQuotation).filter_by(id=token.quotation_id).first();client=db.query(Client).filter_by(id=quote.client_id).first()
    disabled=token.used_at is not None or token.expires_at<datetime.utcnow() or quote.status!="Sent"
    state=f"This quotation was {token.decision.lower()}." if token.decision else ("This response link has expired or is no longer active." if disabled else "Please accept or reject this quotation.")
    buttons="" if disabled else f'<form method="post" action="/api/quotation-response/{raw_token}/accept"><button class="accept">Accept quotation</button></form><form method="post" action="/api/quotation-response/{raw_token}/reject"><textarea name="comments" placeholder="Optional rejection reason"></textarea><button class="reject">Reject quotation</button></form>'
    return HTMLResponse(f'''<!doctype html><html><head><meta name="viewport" content="width=device-width"><title>{quote.quotation_number}</title><style>body{{font-family:system-ui;background:#f4f7fb;color:#17233a;padding:40px}}main{{max-width:680px;margin:auto;background:white;padding:32px;border-radius:14px;box-shadow:0 10px 30px #0f172a18}}h1{{margin:0 0 8px}}.meta{{color:#64748b}}.total{{font-size:28px;font-weight:800;margin:28px 0}}form{{margin:12px 0}}button{{border:0;border-radius:8px;padding:12px 18px;color:white;font-weight:700;cursor:pointer}}.accept{{background:#16a34a}}.reject{{background:#dc2626}}textarea{{display:block;width:100%;box-sizing:border-box;padding:10px;margin-bottom:8px;border:1px solid #cbd5e1;border-radius:7px}}</style></head><body><main><p class="meta">GLOBESCTIVE EXHIBITION</p><h1>{quote.quotation_number}</h1><p>{client.company_name if client else ''}</p><p class="total">{quote.currency} {float(quote.amount):,.2f}</p><p>{state}</p>{buttons}</main></body></html>''')


@public_router.post("/{raw_token}/{decision}",response_class=HTMLResponse)
def client_decision(raw_token:str,decision:str,comments:str|None=Form(None),db:Session=Depends(get_db)):
    if decision not in {"accept","reject"}: raise HTTPException(status_code=404,detail="Unknown decision")
    token=response_token(db,raw_token);quote=db.query(ClientQuotation).filter_by(id=token.quotation_id).first();actor=db.query(User).filter_by(id=quote.sales_executive_id).first()
    if token.used_at or quote.status!="Sent": raise HTTPException(status_code=409,detail="This quotation has already been answered")
    if token.expires_at<datetime.utcnow() or not quote.expiry_date or quote.expiry_date<date.today(): quote.status="Expired";history(db,quote,actor,"Expired","Client response link expired");db.commit();raise HTTPException(status_code=409,detail="This quotation has expired")
    token.used_at=datetime.utcnow();token.decision=decision.title()
    if decision=="reject": quote.status="Rejected";quote.rejected_at=datetime.utcnow();history(db,quote,actor,"Rejected",f"Client rejected quotation{': '+comments if comments else ''}")
    else: quote.status="Accepted";quote.accepted_at=datetime.utcnow();history(db,quote,actor,"Accepted","Accepted by client through secure email link");convert_accepted_quote(db,quote,actor)
    db.commit();return HTMLResponse(f"<html><body style='font-family:system-ui;text-align:center;padding:60px'><h1>Quotation {token.decision}</h1><p>{quote.quotation_number} is now <strong>{quote.status}</strong>.</p><p>You may close this page.</p></body></html>")


def pdf_bytes(db,quote):
    data=serialize(db,quote,True);lines=["GLOBESCTIVE EXHIBITION","PROFESSIONAL QUOTATION",f"Quote: {data['quote_number']}  Revision: {data['revision_number']}",f"Client: {data['client']}",f"Exhibition: {data['exhibition'] or '-'}  Booth: {data['booth'] or '-'}",f"Issue: {data['issue_date']}  Expiry: {data['expiry_date']}",""]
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
