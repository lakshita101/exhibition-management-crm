from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
import os
import smtplib
from email.message import EmailMessage
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_role
from app.routers.notifications import create_notification
from app.models import (Booth, BoothAuditLog, BoothBooking, Client, ClientQuotation,
                        DesignRequest, Invoice, InvoiceAuditLog, InvoiceLineItem, InvoicePayment,
                        Lead, LeadActivity, QuotationLineItem, User)

router = APIRouter(prefix="/api/invoices", tags=["Invoice Management"])
ROLES = ["Sales Executive", "Sales Manager", "Finance Team", "Administrator"]
PAYMENT_METHODS = ["Bank Transfer", "UPI", "Credit Card", "Debit Card", "Cheque", "Cash", "Online Payment Gateway"]
PAYMENT_STATUSES = ["Pending", "Partial", "Paid", "Failed", "Refunded"]
INVOICE_STATUSES = ["Draft", "Generated", "Sent", "Paid", "Partially Paid", "Overdue", "Cancelled"]
LINE_ITEM_SERVICES = ["Booth Rental", "Fabrication", "Graphics", "Furniture", "Lighting", "Electricity", "Internet", "Cleaning", "Security", "Logistics", "Additional Services"]


def money(value):
    return Decimal(value or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def send_invoice_email(recipient, invoice, pdf_bytes):
    host=os.getenv("SMTP_HOST");port=int(os.getenv("SMTP_PORT","587"));username=os.getenv("SMTP_USERNAME");password=os.getenv("SMTP_PASSWORD")
    sender=os.getenv("SMTP_FROM_EMAIL") or username;use_tls=os.getenv("SMTP_USE_TLS","true").lower() in {"1","true","yes"};use_ssl=os.getenv("SMTP_USE_SSL","false").lower() in {"1","true","yes"}
    if not host or not sender: raise RuntimeError("Email is not configured. Set SMTP_HOST and SMTP_FROM_EMAIL (plus SMTP credentials if required).")
    message=EmailMessage();message["From"]=sender;message["To"]=recipient;message["Subject"]=f"Invoice {invoice.invoice_number}"
    message.set_content(f"Please find invoice {invoice.invoice_number} attached. Payment is due on {invoice.due_date}.")
    message.add_attachment(pdf_bytes,maintype="application",subtype="pdf",filename=f"{invoice.invoice_number}.pdf")
    smtp_class=smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
    with smtp_class(host,port,timeout=20) as server:
        if not use_ssl and use_tls: server.starttls()
        if username: server.login(username,password or "")
        server.send_message(message)


class InvoiceLinePayload(BaseModel):
    description: Literal["Booth Rental", "Fabrication", "Graphics", "Furniture", "Lighting", "Electricity", "Internet", "Cleaning", "Security", "Logistics", "Additional Services"]
    quantity: Decimal = Field(gt=0)
    unit_price: Decimal = Field(ge=0)
    gst_rate: Decimal = Field(default=18, ge=0, le=100)


class InvoicePayload(BaseModel):
    client_id: int
    quotation_id: int | None = None
    invoice_date: date
    due_date: date
    currency: str = "INR"
    discount: Decimal = Field(default=0, ge=0)
    payment_terms: str | None = None
    line_items: list[InvoiceLinePayload] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_dates(self):
        if self.due_date < self.invoice_date:
            raise ValueError("Due date cannot be before invoice date")
        return self


class PaymentPayload(BaseModel):
    amount: Decimal = Field(gt=0)
    payment_method: Literal["Bank Transfer", "UPI", "Credit Card", "Debit Card", "Cheque", "Cash", "Online Payment Gateway"]
    reference: str | None = None
    notes: str | None = None


class RefundPayload(BaseModel):
    notes: str | None = None


def invoice_query(db, user):
    query = db.query(Invoice)
    if user.role.name == "Sales Executive":
        query = query.join(Client, Invoice.client_id == Client.id).filter(Client.assigned_to == user.id)
    return query


def get_invoice(db, invoice_id, user):
    invoice = invoice_query(db, user).filter(Invoice.id == invoice_id).first()
    if not invoice:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice


def audit(db, invoice, user, action, details=None):
    db.add(InvoiceAuditLog(invoice_id=invoice.id, actor_id=user.id, action=action, details=details))


def sync_booth_from_payment(db, invoice, user):
    """Drive linked booth status exclusively from Module 9 payment records."""
    if not invoice.booth_booking_id:
        return
    booking = db.query(BoothBooking).filter_by(id=invoice.booth_booking_id).first()
    if not booking or booking.status in {"Cancelled", "Expired", "Completed"}:
        return
    booth = db.query(Booth).filter_by(id=booking.booth_id).first()
    if not booth:
        return
    if money(invoice.balance_due) == 0 and money(invoice.amount) > 0:
        booking.status = "Confirmed"
        booking.confirmed_at = booking.confirmed_at or datetime.utcnow()
        booking.expires_at = None
        booth.booking_status = "Confirmed"
        booth.availability_status = "Confirmed"
        booth.reservation_expires_at = None
        action = "booking_confirmed_from_payment"
        create_notification(db, booking.sales_executive_id, "Booking Confirmed", f"Booking confirmed: {booking.booking_code}",
                            f"Booth {booth.booth_number} for {booking.client.company_name} was confirmed after full payment.",
                            "Booth", booth.id, "/booths", f"booking-confirmed:{booking.id}")
        from app.design_service import ensure_design_request
        ensure_design_request(db, booking, user.id)
    else:
        booking.status = "Payment Pending"
        booth.booking_status = "Payment Pending"
        booth.availability_status = "Reserved"
        action = "partial_payment_recorded"
    details = f'{{"invoice":"{invoice.invoice_number}","paid":"{invoice.paid_amount}","balance":"{invoice.balance_due}"}}'
    db.add(BoothAuditLog(booth_id=booth.id, actor_id=user.id, action=action, details=details))


def sync_booth_from_invoice_sent(db, invoice, user):
    """Move an accepted booth booking into collection after email delivery."""
    if not invoice.booth_booking_id:
        return
    booking = db.query(BoothBooking).filter_by(id=invoice.booth_booking_id).first()
    if not booking or booking.status not in {"Reserved", "Booked"}:
        return
    booth = db.query(Booth).filter_by(id=booking.booth_id).first()
    if not booth:
        return
    booking.status = "Payment Pending"
    booth.booking_status = "Payment Pending"
    booth.availability_status = "Reserved"
    db.add(BoothAuditLog(
        booth_id=booth.id,
        actor_id=user.id,
        action="invoice_sent_payment_pending",
        details=f'{{"invoice":"{invoice.invoice_number}","status":"Payment Pending"}}',
    ))


def calculate(lines, discount):
    subtotal = Decimal(0); gst = Decimal(0); calculated = []
    for line in lines:
        base = money(line.quantity * line.unit_price)
        tax = money(base * line.gst_rate / Decimal(100))
        calculated.append((line, money(base + tax)))
        subtotal += base; gst += tax
    if discount > subtotal + gst:
        raise HTTPException(status_code=422, detail="Discount cannot exceed the invoice total")
    return calculated, money(subtotal), money(gst), money(subtotal + gst - discount)


def refresh_status(invoice):
    invoice.balance_due = money(max(Decimal(0), money(invoice.amount) - money(invoice.paid_amount)))
    if invoice.status in {"Draft", "Cancelled"}: return
    if invoice.balance_due == 0 and money(invoice.amount) > 0: invoice.status = "Paid"
    elif money(invoice.paid_amount) > 0: invoice.status = "Partially Paid"
    elif invoice.due_date and invoice.due_date < date.today(): invoice.status = "Overdue"
    elif invoice.generated_at: invoice.status = "Sent" if invoice.sent_at else "Generated"
    else: invoice.status = "Draft"


def sync_overdue(db):
    rows = db.query(Invoice).filter(Invoice.due_date < date.today(), Invoice.balance_due > 0,
                                    Invoice.status.in_(["Generated", "Sent"])).all()
    for row in rows: row.status = "Overdue"
    if rows: db.commit()


def payment_status(db, invoice):
    payments = db.query(InvoicePayment).filter_by(invoice_id=invoice.id).order_by(InvoicePayment.id.desc()).all()
    if payments and all(row.status == "Refunded" for row in payments): return "Refunded"
    if payments and payments[0].status == "Failed" and money(invoice.paid_amount) == 0: return "Failed"
    if money(invoice.paid_amount) <= 0: return "Pending"
    if money(invoice.balance_due) > 0: return "Partial"
    return "Paid"


def serialize(db, invoice, detail=False):
    # Legacy/automatically-created invoices must always expose usable dates.
    if not invoice.invoice_date:
        invoice.invoice_date = (invoice.issued_at or datetime.utcnow()).date()
    if not invoice.due_date:
        invoice.due_date = invoice.invoice_date + timedelta(days=7)
    refresh_status(invoice)
    client = db.query(Client).filter_by(id=invoice.client_id).first()
    quote = db.query(ClientQuotation).filter_by(id=invoice.quotation_id).first() if invoice.quotation_id else None
    result = {"id": invoice.id, "invoice_number": invoice.invoice_number, "invoice_date": invoice.invoice_date,
              "due_date": invoice.due_date, "client_id": invoice.client_id,
              "client": client.company_name if client else "—", "client_email": client.email if client else None,
              "quotation_id": invoice.quotation_id, "quotation": quote.quotation_number if quote else None,
              "currency": invoice.currency or "INR", "subtotal": float(invoice.subtotal or 0),
              "gst_amount": float(invoice.gst_amount or 0), "discount": float(invoice.discount or 0),
              "total": float(invoice.amount or 0), "amount_paid": float(invoice.paid_amount or 0),
              "balance_due": float(invoice.balance_due or 0), "payment_terms": invoice.payment_terms,
              "status": invoice.status, "payment_status": payment_status(db, invoice),
              "generated_at": invoice.generated_at, "sent_at": invoice.sent_at}
    if detail:
        result["line_items"] = [{"id": x.id, "description": x.description, "quantity": float(x.quantity),
                                  "unit_price": float(x.unit_price), "gst_rate": float(x.gst_rate),
                                  "line_total": float(x.line_total)} for x in db.query(InvoiceLineItem).filter_by(invoice_id=invoice.id).all()]
        result["payments"] = [{"id": x.id, "receipt_number": x.receipt_number, "amount": float(x.amount),
                                "payment_method": x.payment_method, "status": x.status, "reference": x.reference, "notes": x.notes,
                                "received_at": x.received_at, "received_by": x.receiver.name} for x in db.query(InvoicePayment).filter_by(invoice_id=invoice.id).order_by(InvoicePayment.received_at.desc()).all()]
        result["audit"] = [{"action": x.action, "details": x.details, "actor": x.actor.name,
                             "created_at": x.created_at} for x in db.query(InvoiceAuditLog).filter_by(invoice_id=invoice.id).order_by(InvoiceAuditLog.created_at.desc()).all()]
    return result


def replace_lines(db, invoice, payload):
    rows, subtotal, gst, total = calculate(payload.line_items, payload.discount)
    db.query(InvoiceLineItem).filter_by(invoice_id=invoice.id).delete()
    for line, line_total in rows:
        db.add(InvoiceLineItem(invoice_id=invoice.id, **line.model_dump(), line_total=line_total))
    invoice.subtotal = subtotal; invoice.gst_amount = gst; invoice.discount = money(payload.discount)
    invoice.amount = total; invoice.balance_due = money(total - money(invoice.paid_amount))


@router.get("/options")
def options(user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    clients = db.query(Client).filter_by(is_archived=False)
    quotes = db.query(ClientQuotation).filter(ClientQuotation.status.in_(["Accepted", "Converted"]))
    if user.role.name == "Sales Executive":
        clients = clients.filter(Client.assigned_to == user.id); quotes = quotes.filter(ClientQuotation.sales_executive_id == user.id)
    return {"clients": [{"id": x.id, "name": x.company_name} for x in clients.all()],
            "quotations": [{"id": x.id, "number": x.quotation_number, "client_id": x.client_id} for x in quotes.all()],
            "payment_methods": PAYMENT_METHODS, "payment_statuses": PAYMENT_STATUSES, "invoice_statuses": INVOICE_STATUSES,
            "line_item_services": LINE_ITEM_SERVICES}


@router.get("")
def list_invoices(payment_status_filter: str | None = None, status_filter: str | None = None, user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    if payment_status_filter and payment_status_filter not in PAYMENT_STATUSES: raise HTTPException(status_code=422, detail="Invalid payment status")
    if status_filter and status_filter not in INVOICE_STATUSES: raise HTTPException(status_code=422, detail="Invalid invoice status")
    sync_overdue(db);query=invoice_query(db,user)
    if status_filter: query=query.filter(Invoice.status==status_filter)
    rows=[serialize(db,x) for x in query.order_by(Invoice.issued_at.desc()).all()]
    return [row for row in rows if not payment_status_filter or row["payment_status"]==payment_status_filter]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_invoice(payload: InvoicePayload, user: User = Depends(require_role(["Sales Executive", "Finance Team", "Administrator"])), db: Session = Depends(get_db)):
    client = db.query(Client).filter_by(id=payload.client_id, is_archived=False).first()
    if not client: raise HTTPException(status_code=404, detail="Client not found")
    if user.role.name == "Sales Executive" and client.assigned_to != user.id: raise HTTPException(status_code=403, detail="Client is not assigned to you")
    if payload.quotation_id:
        quote = db.query(ClientQuotation).filter_by(id=payload.quotation_id, client_id=client.id).first()
        if not quote: raise HTTPException(status_code=404, detail="Quotation reference not found")
        if db.query(Invoice).filter_by(quotation_id=quote.id).first(): raise HTTPException(status_code=409, detail="An invoice already exists for this quotation")
    invoice = Invoice(invoice_number="PENDING", client_id=client.id, quotation_id=payload.quotation_id,
                      invoice_date=payload.invoice_date, due_date=payload.due_date, currency=payload.currency,
                      payment_terms=payload.payment_terms, status="Draft", issued_at=datetime.utcnow())
    db.add(invoice); db.flush(); invoice.invoice_number = f"INV-{datetime.utcnow().year}-{invoice.id:06d}"
    replace_lines(db, invoice, payload); audit(db, invoice, user, "invoice_created", "Draft invoice created")
    db.commit(); db.refresh(invoice); return serialize(db, invoice, True)


@router.post("/from-quotation/{quote_id}", status_code=status.HTTP_201_CREATED)
def from_quotation(quote_id: int, user: User = Depends(require_role(["Finance Team", "Administrator"])), db: Session = Depends(get_db)):
    existing = db.query(Invoice).filter_by(quotation_id=quote_id).first()
    if existing: return serialize(db, existing, True)
    quote = db.query(ClientQuotation).filter_by(id=quote_id).first()
    if not quote or quote.status not in {"Accepted", "Converted"}: raise HTTPException(status_code=409, detail="Only accepted quotations can generate invoices")
    lines = db.query(QuotationLineItem).filter_by(quotation_id=quote.id).all()
    payload = InvoicePayload(client_id=quote.client_id, quotation_id=quote.id, invoice_date=date.today(),
        due_date=date.today() + timedelta(days=7), currency=quote.currency or "INR", discount=quote.discount or 0,
        payment_terms="Payment due within 7 days", line_items=[InvoiceLinePayload(description=x.service, quantity=x.quantity, unit_price=x.unit_price, gst_rate=x.gst_rate) for x in lines])
    return create_invoice(payload, user, db)


@router.get("/{invoice_id}")
def detail(invoice_id: int, user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    return serialize(db, get_invoice(db, invoice_id, user), True)


@router.put("/{invoice_id}")
def update(invoice_id: int, payload: InvoicePayload, user: User = Depends(require_role(["Sales Executive", "Finance Team", "Administrator"])), db: Session = Depends(get_db)):
    invoice = get_invoice(db, invoice_id, user)
    if invoice.status != "Draft": raise HTTPException(status_code=409, detail="Only Draft invoices can be edited")
    invoice.client_id = payload.client_id; invoice.quotation_id = payload.quotation_id
    invoice.invoice_date = payload.invoice_date; invoice.due_date = payload.due_date
    invoice.currency = payload.currency; invoice.payment_terms = payload.payment_terms
    replace_lines(db, invoice, payload); audit(db, invoice, user, "invoice_updated")
    db.commit(); return serialize(db, invoice, True)


@router.post("/{invoice_id}/generate")
def generate(invoice_id: int, user: User = Depends(require_role(["Finance Team", "Administrator"])), db: Session = Depends(get_db)):
    invoice = get_invoice(db, invoice_id, user)
    refresh_status(invoice)
    if invoice.status != "Draft": raise HTTPException(status_code=409, detail="Only Draft invoices can be generated")
    invoice.invoice_date = date.today()
    invoice.due_date = invoice.invoice_date + timedelta(days=7)
    invoice.generated_at = datetime.utcnow(); invoice.status = "Generated"; audit(db, invoice, user, "invoice_generated")
    db.commit(); return serialize(db, invoice)


@router.post("/{invoice_id}/send")
def send_invoice(invoice_id: int, user: User = Depends(require_role(["Finance Team", "Administrator"])), db: Session = Depends(get_db)):
    invoice = get_invoice(db, invoice_id, user)
    if invoice.status != "Generated": raise HTTPException(status_code=409, detail="Only Generated invoices can be sent")
    client = db.query(Client).filter_by(id=invoice.client_id).first()
    if not client or not client.email: raise HTTPException(status_code=422, detail="The client does not have a registered email address")
    try: send_invoice_email(client.email, invoice, invoice_document_bytes(db, invoice))
    except Exception as exc: raise HTTPException(status_code=502, detail=f"Invoice email delivery failed: {exc}")
    invoice.sent_at = datetime.utcnow(); invoice.status = "Sent"; audit(db, invoice, user, "invoice_sent")
    sync_booth_from_invoice_sent(db, invoice, user)
    db.commit(); return serialize(db, invoice)


@router.post("/{invoice_id}/mark-sent", include_in_schema=False)
def mark_sent(invoice_id: int, user: User = Depends(require_role(["Finance Team", "Administrator"])), db: Session = Depends(get_db)):
    return send_invoice(invoice_id, user, db)


@router.post("/{invoice_id}/payments", status_code=status.HTTP_201_CREATED)
def record_payment(invoice_id: int, payload: PaymentPayload, user: User = Depends(require_role(["Finance Team", "Administrator"])), db: Session = Depends(get_db)):
    invoice = get_invoice(db, invoice_id, user)
    if invoice.status in {"Draft", "Cancelled", "Paid"}: raise HTTPException(status_code=409, detail="Payment cannot be recorded for this invoice")
    if invoice.status == "Generated": raise HTTPException(status_code=409, detail="Send the invoice to the client before recording payment")
    if money(payload.amount) > money(invoice.balance_due): raise HTTPException(status_code=422, detail="Payment cannot exceed the balance due")
    payment = InvoicePayment(invoice_id=invoice.id, receipt_number="PENDING", amount=money(payload.amount),
        payment_method=payload.payment_method, status="Paid", reference=payload.reference, notes=payload.notes, received_by=user.id)
    db.add(payment); db.flush(); payment.receipt_number = f"RCT-{datetime.utcnow().year}-{payment.id:06d}"
    invoice.paid_amount = money(invoice.paid_amount) + payment.amount; refresh_status(invoice)
    sync_booth_from_payment(db, invoice, user)
    if money(invoice.balance_due) == 0 and money(invoice.amount) > 0:
        client = db.query(Client).filter_by(id=invoice.client_id).first()
        if client:
            client.workflow_stage = "Closed Client"
            if client.client_type == "Design Client":
                lead_id = client.converted_from_lead_id
                if not lead_id:
                    request = db.query(DesignRequest).filter_by(client_id=client.id).order_by(DesignRequest.id.desc()).first()
                    lead_id = request.lead_id if request else None
                lead = db.query(Lead).filter_by(id=lead_id).first() if lead_id else None
                if lead and lead.status != "Converted":
                    lead.status = "Converted"
                    db.add(LeadActivity(lead_id=lead.id, actor_id=user.id, activity_type="Conversion",
                        description=f"Design Client closed after full payment of {invoice.invoice_number}"))
    audit(db, invoice, user, "payment_recorded", f"{payment.receipt_number}: {payment.amount} via {payload.payment_method}")
    db.commit(); db.refresh(payment)
    return {"invoice": serialize(db, invoice, True), "receipt_number": payment.receipt_number}


@router.post("/{invoice_id}/payments/{payment_id}/refund")
def refund_payment(invoice_id: int, payment_id: int, payload: RefundPayload,
                   user: User = Depends(require_role(["Finance Team", "Administrator"])), db: Session = Depends(get_db)):
    invoice = get_invoice(db, invoice_id, user)
    payment = db.query(InvoicePayment).filter_by(id=payment_id, invoice_id=invoice.id).first()
    if not payment: raise HTTPException(status_code=404, detail="Payment not found")
    if payment.status == "Refunded": raise HTTPException(status_code=409, detail="This payment has already been refunded")
    if payment.status != "Paid": raise HTTPException(status_code=409, detail="Only a successful payment can be refunded")
    payment.status = "Refunded"
    payment.notes = " · ".join(value for value in [payment.notes, payload.notes or "Refund recorded"] if value)
    invoice.paid_amount = money(max(Decimal(0), money(invoice.paid_amount) - money(payment.amount)))
    refresh_status(invoice); sync_booth_from_payment(db, invoice, user)
    audit(db, invoice, user, "payment_refunded", f"{payment.receipt_number}: {payment.amount}")
    db.commit()
    return {"invoice": serialize(db, invoice, True), "refunded_receipt_number": payment.receipt_number}


@router.delete("/{invoice_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete(invoice_id: int, user: User = Depends(require_role(["Finance Team", "Administrator"])), db: Session = Depends(get_db)):
    invoice = get_invoice(db, invoice_id, user)
    if invoice.status == "Paid" or money(invoice.paid_amount) > 0: raise HTTPException(status_code=409, detail="Paid invoices cannot be deleted")
    db.query(InvoiceLineItem).filter_by(invoice_id=invoice.id).delete(); db.query(InvoiceAuditLog).filter_by(invoice_id=invoice.id).delete()
    db.delete(invoice); db.commit()


def simple_pdf(lines):
    content = "BT /F1 10 Tf 48 790 Td 14 TL " + " ".join(f"({str(line).replace(chr(92), chr(92)*2).replace('(', chr(92)+'(').replace(')', chr(92)+')')}) Tj T*" for line in lines) + " ET"
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>", "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>", f"<< /Length {len(content.encode())} >>\nstream\n{content}\nendstream", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    output=bytearray(b"%PDF-1.4\n"); offsets=[]
    for i,obj in enumerate(objects,1): offsets.append(len(output)); output.extend(f"{i} 0 obj\n{obj}\nendobj\n".encode())
    xref=len(output); output.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets: output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(f"trailer << /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()); return bytes(output)


def invoice_document_bytes(db, invoice):
    data=serialize(db,invoice,True)
    lines=["GLOBESCTIVE EXHIBITION", "TAX INVOICE", f"Invoice: {data['invoice_number']}", f"Client: {data['client']}", f"Quotation: {data['quotation'] or '-'}", f"Invoice date: {data['invoice_date']}  Due: {data['due_date']}", ""]
    lines += [f"{x['description']} | {x['quantity']} x {x['unit_price']:.2f} | {x['line_total']:.2f}" for x in data['line_items']]
    lines += ["", f"Subtotal: {data['subtotal']:.2f}", f"GST: {data['gst_amount']:.2f}", f"Discount: {data['discount']:.2f}", f"TOTAL {data['currency']}: {data['total']:.2f}", f"Paid: {data['amount_paid']:.2f}", f"Balance: {data['balance_due']:.2f}"]
    return simple_pdf(lines)


@router.get("/{invoice_id}/pdf")
def invoice_pdf(invoice_id: int, user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    invoice=get_invoice(db,invoice_id,user)
    return StreamingResponse(BytesIO(invoice_document_bytes(db,invoice)), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{invoice.invoice_number}.pdf"'})


@router.get("/{invoice_id}/receipts/{payment_id}/pdf")
def receipt_pdf(invoice_id: int, payment_id: int, user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    invoice=get_invoice(db,invoice_id,user); payment=db.query(InvoicePayment).filter_by(id=payment_id,invoice_id=invoice.id).first()
    if not payment: raise HTTPException(status_code=404,detail="Receipt not found")
    data=serialize(db,invoice); lines=["GLOBESCTIVE EXHIBITION", "PAYMENT RECEIPT", f"Receipt: {payment.receipt_number}", f"Invoice: {invoice.invoice_number}", f"Client: {data['client']}", f"Received: {payment.received_at} UTC", f"Method: {payment.payment_method}", f"Reference: {payment.reference or '-'}", f"AMOUNT {data['currency']}: {float(payment.amount):.2f}"]
    return StreamingResponse(BytesIO(simple_pdf(lines)),media_type="application/pdf",headers={"Content-Disposition":f'attachment; filename="{payment.receipt_number}.pdf"'})
