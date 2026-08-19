import json
import re
import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_role
from app.document_service import archive_external_document, register_external_document
from app.routers.notifications import create_notification, notify_managers
from app.models import (Booth, BoothAttachment, BoothAuditLog, BoothBooking, BoothCategory,
                        Client, ClientQuotation, Exhibition, Invoice, QuotationLineItem,
                        QuotationStatusHistory, User)

router = APIRouter(prefix="/api/booths", tags=["Booth & Stall Management"])
ROLES = ["Sales Manager", "Sales Executive", "Administrator"]
MANAGERS = ["Sales Manager", "Administrator"]
FILES = Path(__file__).resolve().parents[2] / "booth_uploads"
CATEGORIES = ["Shell Scheme Booth", "Bare Space Booth", "Premium Booth", "Corner Booth", "Island Booth", "Pavilion Booth", "Outdoor Booth", "Custom Designed Booth"]
ACTIVE_BOOKING_STATUSES = {"Reserved", "Payment Pending", "Booked", "Confirmed", "Occupied"}
ALLOWED = {"application/pdf", "image/jpeg", "image/png", "image/webp"}


class BoothPayload(BaseModel):
    exhibition_id: int
    hall_number: str = Field(min_length=1)
    booth_number: str = Field(min_length=1)
    category_id: int
    area: Decimal = Field(gt=0)
    width: Decimal = Field(gt=0)
    length: Decimal = Field(gt=0)
    price_per_sqm: Decimal = Field(ge=0)
    gst_rate: Decimal = Field(default=Decimal("18"), ge=0, le=100)
    discount: Decimal = Field(default=Decimal("0"), ge=0)
    is_published: bool = True

    @field_validator("hall_number", "booth_number")
    @classmethod
    def normalize_identifiers(cls, value):
        return value.strip()

    @model_validator(mode="after")
    def discount_is_valid(self):
        # Area is authoritative from physical dimensions, never manual input.
        self.area = money(self.width * self.length)
        subtotal = self.area * self.price_per_sqm
        if self.discount > 0 and self.discount >= subtotal:
            raise ValueError("Discount must be less than 100% of the booth price")
        return self


class GeneratePayload(BaseModel):
    exhibition_id: int
    hall_number: str = Field(min_length=1)
    prefix: str = "B"
    start_number: int = Field(default=1, ge=1)
    quantity: int = Field(ge=1, le=500)
    category_id: int
    area: Decimal = Field(gt=0)
    width: Decimal = Field(gt=0)
    length: Decimal = Field(gt=0)
    price_per_sqm: Decimal = Field(ge=0)
    gst_rate: Decimal = Field(default=Decimal("18"), ge=0, le=100)
    discount: Decimal = Field(default=Decimal("0"), ge=0)


class ReservePayload(BaseModel):
    client_id: int
    reservation_hours: int = Field(default=24, ge=1, le=720)
    discount: Decimal | None = Field(default=None, ge=0)
    notes: str | None = None


class ReassignPayload(BaseModel):
    client_id: int
    sales_executive_id: int


class MergePayload(BaseModel):
    booth_ids: list[int] = Field(min_length=2)
    booth_number: str = Field(min_length=1)

    @field_validator("booth_number")
    @classmethod
    def normalize_booth_number(cls, value):
        return value.strip()


class SplitPart(BaseModel):
    booth_number: str = Field(min_length=1)
    area: Decimal = Field(gt=0)
    width: Decimal = Field(gt=0)
    length: Decimal = Field(gt=0)

    @field_validator("booth_number")
    @classmethod
    def normalize_booth_number(cls, value):
        return value.strip()

    @model_validator(mode="after")
    def calculate_area(self):
        self.area = money(self.width * self.length)
        return self


class SplitPayload(BaseModel):
    parts: list[SplitPart] = Field(min_length=2)


def money(value):
    return Decimal(value or 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def pricing(area, rate, discount, gst_rate):
    total = money(Decimal(area) * Decimal(rate)); discount = money(discount)
    gst = money(total * Decimal(gst_rate) / Decimal("100"))
    if discount > 0 and discount >= total: raise HTTPException(status_code=422, detail="Discount must be less than 100% of the booth price")
    return total, gst, money(total + gst - discount)


def seed_categories(db: Session):
    existing = {row.name for row in db.query(BoothCategory).all()}
    for name in CATEGORIES:
        if name not in existing: db.add(BoothCategory(name=name))
    db.commit()


def audit(db, booth, actor, action, details=None):
    db.add(BoothAuditLog(booth_id=booth.id, actor_id=actor.id, action=action, details=json.dumps(details, default=str) if details else None))


def utc_iso(value):
    return f"{value.isoformat()}Z" if value else None


def normalize_booking_timestamps(db: Session):
    changed = False
    for booking in db.query(BoothBooking).all():
        reserved_audit = db.query(BoothAuditLog).filter(BoothAuditLog.booth_id == booking.booth_id, BoothAuditLog.action == "reserved", BoothAuditLog.details.contains(booking.booking_code)).order_by(BoothAuditLog.id.desc()).first()
        if reserved_audit and booking.reserved_at and abs((reserved_audit.created_at - booking.reserved_at).total_seconds()) > 60:
            duration = booking.expires_at - booking.reserved_at if booking.expires_at else None
            booking.reserved_at = reserved_audit.created_at
            if duration: booking.expires_at = reserved_audit.created_at + duration
            changed = True
        if booking.confirmed_at:
            confirmed_audit = db.query(BoothAuditLog).filter(BoothAuditLog.booth_id == booking.booth_id, BoothAuditLog.action == "booking_confirmed").order_by(BoothAuditLog.id.desc()).first()
            if confirmed_audit and abs((confirmed_audit.created_at - booking.confirmed_at).total_seconds()) > 60:
                booking.confirmed_at = confirmed_audit.created_at; changed = True
    if changed: db.commit()


def expire_reservations(db: Session):
    now = datetime.utcnow()
    bookings = db.query(BoothBooking).filter(BoothBooking.status.in_(["Reserved", "Payment Pending", "Booked"]), BoothBooking.expires_at.isnot(None), BoothBooking.expires_at <= now).all()
    for booking in bookings:
        booth = booking.booth
        booking.status = "Expired"; booking.cancelled_at = now
        booth.availability_status = "Available"; booth.booking_status = "Available"
        booth.assigned_client_id = None; booth.sales_executive_id = None; booth.reservation_expires_at = None
        db.add(BoothAuditLog(booth_id=booth.id, actor_id=booking.sales_executive_id, action="automatic_reservation_expired", details=json.dumps({"booking": booking.booking_code, "expired_at": now}, default=str)))
    today = date.today()
    occupied = db.query(Booth).join(Exhibition).filter(Booth.booking_status == "Confirmed", Exhibition.start_date <= today, Exhibition.end_date >= today).all()
    for booth in occupied:
        booth.availability_status = "Occupied"; booth.booking_status = "Occupied"
        booking = db.query(BoothBooking).filter(BoothBooking.booth_id == booth.id, BoothBooking.status == "Confirmed").order_by(BoothBooking.id.desc()).first()
        if booking: booking.status = "Occupied"
        actor_id = booth.sales_executive_id or booth.exhibition.created_by
        if actor_id: db.add(BoothAuditLog(booth_id=booth.id, actor_id=actor_id, action="automatic_exhibition_started", details=json.dumps({"status": "Occupied", "start_date": booth.exhibition.start_date}, default=str)))
    completed = db.query(Booth).join(Exhibition).filter(Booth.booking_status.in_(["Confirmed", "Occupied"]), Exhibition.end_date < today).all()
    for booth in completed:
        booth.availability_status = "Completed"; booth.booking_status = "Completed"
        booking = db.query(BoothBooking).filter(BoothBooking.booth_id == booth.id, BoothBooking.status.in_(["Confirmed", "Occupied"])).order_by(BoothBooking.id.desc()).first()
        if booking: booking.status = "Completed"
        actor_id = booth.sales_executive_id or booth.exhibition.created_by
        if actor_id: db.add(BoothAuditLog(booth_id=booth.id, actor_id=actor_id, action="automatic_exhibition_completed", details=json.dumps({"status": "Completed", "end_date": booth.exhibition.end_date}, default=str)))
    if bookings or occupied or completed: db.commit()


def serialize(booth: Booth):
    return {"id": booth.id, "booth_id": booth.booth_code or f"BOOTH-{booth.id:06d}", "exhibition_id": booth.exhibition_id,
            "exhibition": booth.exhibition.name, "hall_number": booth.hall_number, "booth_number": booth.booth_number,
            "booth_type": booth.category.name, "category_id": booth.category_id, "area": float(booth.area), "width": float(booth.width),
            "length": float(booth.length), "price_per_sqm": float(booth.price_per_sqm), "total_price": float(booth.total_price),
            "gst_rate": float(booth.gst_rate), "gst_amount": float(booth.gst_amount), "discount": float(booth.discount),
            "final_price": float(booth.final_price), "availability_status": booth.availability_status, "booking_status": booth.booking_status,
            "assigned_client": booth.assigned_client.company_name if booth.assigned_client else None, "assigned_client_id": booth.assigned_client_id,
            "sales_executive": booth.sales_executive.name if booth.sales_executive else None, "sales_executive_id": booth.sales_executive_id,
            "reservation_expires_at": utc_iso(booth.reservation_expires_at), "is_published": booth.is_published, "is_archived": booth.is_archived,
            "parent_booth_id": booth.parent_booth_id}


def get_booth(db, booth_id):
    booth = db.query(Booth).filter_by(id=booth_id).first()
    if not booth: raise HTTPException(status_code=404, detail="Booth not found")
    return booth


def ensure_adjacent_booths(booths: list[Booth]):
    parsed = []
    for booth in booths:
        match = re.fullmatch(r"(.*?)(\d+)", booth.booth_number.strip())
        if not match:
            raise HTTPException(status_code=422, detail="Adjacent booths must use booth numbers ending in a sequence number, for example A10 and A11")
        parsed.append((match.group(1).strip().upper(), int(match.group(2))))
    prefixes = {prefix for prefix, _number in parsed}
    numbers = sorted(number for _prefix, number in parsed)
    if len(prefixes) != 1 or numbers != list(range(numbers[0], numbers[0] + len(numbers))):
        raise HTTPException(status_code=409, detail="Only consecutively numbered adjacent booths can be merged")


@router.get("/options")
def options(user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    seed_categories(db)
    client_query = db.query(Client).filter_by(is_archived=False)
    if user.role.name == "Sales Executive":
        client_query = client_query.filter(Client.assigned_to == user.id)
    return {"categories": [{"id": row.id, "name": row.name} for row in db.query(BoothCategory).filter_by(is_active=True).order_by(BoothCategory.name).all()],
            "exhibitions": [{"id": row.id, "name": row.name, "hall_number": row.hall_number} for row in db.query(Exhibition).filter_by(is_archived=False).order_by(Exhibition.start_date.desc()).all()],
            "clients": [{"id": row.id, "name": row.company_name} for row in client_query.order_by(Client.company_name).all()],
            "executives": [{"id": row.id, "name": row.name} for row in db.query(User).filter(User.role.has(name="Sales Executive"), User.is_active.is_(True)).order_by(User.name).all()]}


@router.get("")
def list_booths(search: str | None = None, exhibition_id: int | None = None, hall: str | None = None, category_id: int | None = None,
                availability: str | None = None, archived: bool = False, user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    normalize_booking_timestamps(db); expire_reservations(db); query = db.query(Booth)
    if archived: query = query.filter(Booth.is_archived.is_(True))
    elif not search: query = query.filter(Booth.is_archived.is_(False))
    if user.role.name == "Sales Executive": query = query.filter(Booth.is_published.is_(True))
    if search:
        value=f"%{search.strip()}%"; query=query.join(Exhibition).outerjoin(Client, Booth.assigned_client_id==Client.id).filter(or_(Booth.booth_code.ilike(value),Booth.booth_number.ilike(value),Exhibition.name.ilike(value),Client.company_name.ilike(value)))
    if exhibition_id: query=query.filter(Booth.exhibition_id==exhibition_id)
    if hall: query=query.filter(Booth.hall_number==hall)
    if category_id: query=query.filter(Booth.category_id==category_id)
    if availability: query=query.filter(Booth.booking_status==availability)
    return [serialize(row) for row in query.order_by(Booth.exhibition_id,Booth.hall_number,Booth.booth_number).all()]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_booth(payload: BoothPayload, manager: User = Depends(require_role(MANAGERS)), db: Session = Depends(get_db)):
    if not db.query(Exhibition).filter_by(id=payload.exhibition_id).first(): raise HTTPException(status_code=404, detail="Exhibition not found")
    if not db.query(BoothCategory).filter_by(id=payload.category_id).first(): raise HTTPException(status_code=404, detail="Booth category not found")
    duplicate = db.query(Booth).filter(Booth.exhibition_id == payload.exhibition_id, Booth.booth_number.ilike(payload.booth_number.strip())).first()
    if duplicate: raise HTTPException(status_code=409, detail="Booth number already exists in this exhibition")
    total,gst,final=pricing(payload.area,payload.price_per_sqm,payload.discount,payload.gst_rate)
    booth=Booth(**payload.model_dump(),total_price=total,gst_amount=gst,final_price=final,availability_status="Available",booking_status="Available")
    db.add(booth)
    try: db.flush()
    except IntegrityError: db.rollback(); raise HTTPException(status_code=409, detail="Booth number already exists in this exhibition")
    booth.booth_code=f"BOOTH-{booth.id:06d}"; audit(db,booth,manager,"created",payload.model_dump()); db.commit(); db.refresh(booth); return serialize(booth)


@router.post("/generate", status_code=status.HTTP_201_CREATED)
def generate_booths(payload: GeneratePayload, manager: User = Depends(require_role(MANAGERS)), db: Session = Depends(get_db)):
    created=[]
    for number in range(payload.start_number,payload.start_number+payload.quantity):
        item=BoothPayload(exhibition_id=payload.exhibition_id,hall_number=payload.hall_number,booth_number=f"{payload.prefix}{number}",category_id=payload.category_id,area=payload.area,width=payload.width,length=payload.length,price_per_sqm=payload.price_per_sqm,gst_rate=payload.gst_rate,discount=payload.discount)
        created.append(create_booth(item,manager,db))
    return {"created":len(created),"booths":created}


@router.get("/{booth_id}")
def booth_detail(booth_id: int, user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    normalize_booking_timestamps(db); expire_reservations(db); booth=get_booth(db,booth_id); result=serialize(booth)
    result["bookings"]=[{"id":row.id,"booking_id":row.booking_code,"client":row.client.company_name,"sales_executive":row.sales_executive.name,"status":row.status,"reserved_at":utc_iso(row.reserved_at),"expires_at":utc_iso(row.expires_at),"final_price":float(row.final_price),"quotation_id":row.quotation_id,"invoice_id":row.invoice_id} for row in db.query(BoothBooking).filter_by(booth_id=booth.id).order_by(BoothBooking.reserved_at.desc()).all()]
    result["history"]=[{"id":row.id,"action":row.action,"details":json.loads(row.details) if row.details else None,"actor":row.actor.name,"created_at":utc_iso(row.created_at)} for row in db.query(BoothAuditLog).filter_by(booth_id=booth.id).order_by(BoothAuditLog.created_at.desc()).all()]
    result["attachments"]=[{"id":row.id,"name":row.original_name,"category":row.category,"content_type":row.content_type,"created_at":row.created_at} for row in db.query(BoothAttachment).filter_by(booth_id=booth.id).order_by(BoothAttachment.created_at.desc()).all()]
    return result


@router.patch("/{booth_id}")
@router.put("/{booth_id}", include_in_schema=False)
def update_booth(booth_id: int,payload:BoothPayload,user:User=Depends(require_role(MANAGERS)),db:Session=Depends(get_db)):
    booth=get_booth(db,booth_id)
    protected=booth.booking_status in {"Confirmed","Occupied","Completed"}
    if protected and user.role.name!="Administrator": raise HTTPException(status_code=403,detail="Confirmed bookings require Administrator approval")
    duplicate = db.query(Booth).filter(Booth.exhibition_id == payload.exhibition_id, Booth.booth_number.ilike(payload.booth_number.strip()), Booth.id != booth.id).first()
    if duplicate: raise HTTPException(status_code=409, detail="Booth number already exists in this exhibition")
    total,gst,final=pricing(payload.area,payload.price_per_sqm,payload.discount,payload.gst_rate); before=serialize(booth)
    for key,value in payload.model_dump().items(): setattr(booth,key,value)
    booth.total_price=total;booth.gst_amount=gst;booth.final_price=final
    try: audit(db,booth,user,"administrator_override" if protected else "updated",{"before":before,"after":payload.model_dump(),"approval":"Administrator role verified" if protected else None});db.commit();db.refresh(booth)
    except IntegrityError: db.rollback();raise HTTPException(status_code=409,detail="Booth number already exists in this exhibition")
    return serialize(booth)


@router.delete("/{booth_id}",status_code=status.HTTP_204_NO_CONTENT)
def delete_booth(booth_id:int,user:User=Depends(require_role(MANAGERS)),db:Session=Depends(get_db)):
    booth=get_booth(db,booth_id)
    if db.query(BoothBooking).filter(BoothBooking.booth_id==booth.id,BoothBooking.status.in_(ACTIVE_BOOKING_STATUSES)).first(): raise HTTPException(status_code=409,detail="Booths with active bookings cannot be deleted")
    booth.is_archived=True;booth.availability_status="Cancelled";booth.booking_status="Cancelled";audit(db,booth,user,"deleted_and_archived",{"reason":"Booth removed from active inventory; history retained"});db.commit()


@router.post("/{booth_id}/reserve",status_code=status.HTTP_201_CREATED)
def reserve_booth(booth_id:int,payload:ReservePayload,executive:User=Depends(require_role(["Sales Executive"])),db:Session=Depends(get_db)):
    expire_reservations(db); client=db.query(Client).filter_by(id=payload.client_id,is_archived=False,assigned_to=executive.id).first()
    if not client: raise HTTPException(status_code=404,detail="Client not found")
    booth=get_booth(db,booth_id); discount=money(payload.discount if payload.discount is not None else booth.discount);total,gst,final=pricing(booth.area,booth.price_per_sqm,discount,booth.gst_rate);reserved_at=datetime.utcnow();expires=reserved_at+timedelta(hours=payload.reservation_hours)
    changed=db.query(Booth).filter(Booth.id==booth.id,Booth.availability_status=="Available",Booth.booking_status=="Available").update({Booth.availability_status:"Reserved",Booth.booking_status:"Reserved",Booth.assigned_client_id:client.id,Booth.sales_executive_id:executive.id,Booth.reservation_expires_at:expires},synchronize_session=False)
    if changed!=1: db.rollback();raise HTTPException(status_code=409,detail="This booth is no longer available")
    booking=BoothBooking(booth_id=booth.id,client_id=client.id,sales_executive_id=executive.id,status="Reserved",reserved_at=reserved_at,expires_at=expires,total_price=total,gst_amount=gst,discount=discount,final_price=final,notes=payload.notes);db.add(booking);db.flush();booking.booking_code=f"BOOTH-BOOK-{booking.id:06d}"
    quote=ClientQuotation(client_id=client.id,exhibition_id=booth.exhibition_id,booth_id=booth.id,sales_executive_id=executive.id,quotation_number=f"QT-BOOTH-{booking.id:06d}",amount=final,subtotal=total,gst_rate=booth.gst_rate,gst_amount=gst,discount=discount,status="Pending Approval",issue_date=reserved_at.date(),expiry_date=expires.date(),currency="INR",notes=payload.notes,booth_booking_id=booking.id);db.add(quote);db.flush()
    db.add(QuotationLineItem(quotation_id=quote.id,service="Booth Rental",description=f"{booth.exhibition.name} · Hall {booth.hall_number} · Booth {booth.booth_number}",quantity=booth.area,unit="Sq. m.",unit_price=booth.price_per_sqm,discount=discount,gst_rate=booth.gst_rate,tax_amount=gst,line_total=final))
    db.add(QuotationStatusHistory(quotation_id=quote.id,actor_id=executive.id,status="Pending Approval",comments="Automatically generated from booth reservation and submitted for manager approval"))
    invoice=Invoice(invoice_number=f"INV-BOOTH-{booking.id:06d}",client_id=client.id,quotation_id=quote.id,exhibition=booth.exhibition.name,amount=final,subtotal=total,gst_rate=booth.gst_rate,gst_amount=gst,discount=discount,balance_due=final,paid_amount=0,currency="INR",status="Draft",invoice_date=reserved_at.date(),due_date=reserved_at.date()+timedelta(days=7),due_at=expires,booth_booking_id=booking.id);db.add(invoice);db.flush();booking.quotation_id=quote.id;booking.invoice_id=invoice.id
    db.refresh(booth);audit(db,booth,executive,"reserved",{"booking":booking.booking_code,"client":client.company_name,"expires_at":expires,"quotation":quote.quotation_number,"invoice":invoice.invoice_number})
    notify_managers(db,client.company_name,f"Booth reservation quotation {quote.quotation_number}","Quotation",quote.id,"/quotations",f"booth-quotation-approval:{quote.id}")
    db.commit();db.refresh(booth);return serialize(booth)


@router.post("/{booth_id}/cancel")
def cancel_reservation(booth_id:int,user:User=Depends(require_role(["Sales Executive","Sales Manager","Administrator"])),db:Session=Depends(get_db)):
    booth=get_booth(db,booth_id);booking=db.query(BoothBooking).filter(BoothBooking.booth_id==booth.id,BoothBooking.status.in_(["Reserved","Payment Pending","Booked"])).order_by(BoothBooking.id.desc()).first()
    if not booking: raise HTTPException(status_code=409,detail="No cancellable reservation exists")
    if user.role.name=="Sales Executive" and booking.sales_executive_id!=user.id: raise HTTPException(status_code=403,detail="You can only cancel your reservations")
    booking.status="Cancelled";booking.cancelled_at=datetime.utcnow();booth.availability_status="Available";booth.booking_status="Available";booth.assigned_client_id=None;booth.sales_executive_id=None;booth.reservation_expires_at=None;audit(db,booth,user,"reservation_cancelled",{"booking":booking.booking_code});db.commit();db.refresh(booth);return serialize(booth)


@router.post("/{booth_id}/reassign")
def reassign_booth(booth_id:int,payload:ReassignPayload,user:User=Depends(require_role(MANAGERS)),db:Session=Depends(get_db)):
    booth=get_booth(db,booth_id)
    protected=booth.booking_status in {"Confirmed","Occupied","Completed"}
    if protected and user.role.name!="Administrator": raise HTTPException(status_code=403,detail="Confirmed bookings require Administrator approval")
    client=db.query(Client).filter_by(id=payload.client_id).first();executive=db.query(User).filter(User.id==payload.sales_executive_id,User.role.has(name="Sales Executive")).first()
    if not client or not executive: raise HTTPException(status_code=422,detail="Client or Sales Executive is invalid")
    before={"client":booth.assigned_client_id,"executive":booth.sales_executive_id};booth.assigned_client_id=client.id;booth.sales_executive_id=executive.id
    booking=db.query(BoothBooking).filter(BoothBooking.booth_id==booth.id,BoothBooking.status.in_(ACTIVE_BOOKING_STATUSES)).order_by(BoothBooking.id.desc()).first()
    if booking: booking.client_id=client.id;booking.sales_executive_id=executive.id
    audit(db,booth,user,"administrator_reassignment_override" if protected else "reassigned",{"before":before,"after":{"client":client.id,"executive":executive.id},"approval":"Administrator role verified" if protected else None});db.commit();db.refresh(booth);return serialize(booth)


@router.post("/{booth_id}/archive")
def archive_booth(booth_id:int,user:User=Depends(require_role(MANAGERS)),db:Session=Depends(get_db)):
    booth=get_booth(db,booth_id)
    if booth.booking_status in ACTIVE_BOOKING_STATUSES: raise HTTPException(status_code=409,detail="Active bookings cannot be archived")
    booth.is_archived=True;audit(db,booth,user,"archived");db.commit();db.refresh(booth);return serialize(booth)


@router.post("/{booth_id}/restore")
def restore_booth(booth_id:int,user:User=Depends(require_role(MANAGERS)),db:Session=Depends(get_db)):
    booth=get_booth(db,booth_id);booth.is_archived=False;audit(db,booth,user,"restored");db.commit();db.refresh(booth);return serialize(booth)


@router.post("/merge",status_code=status.HTTP_201_CREATED)
def merge_booths(payload:MergePayload,user:User=Depends(require_role(MANAGERS)),db:Session=Depends(get_db)):
    booths=db.query(Booth).filter(Booth.id.in_(payload.booth_ids)).all()
    if len(booths)!=len(set(payload.booth_ids)): raise HTTPException(status_code=404,detail="One or more booths were not found")
    first=booths[0]
    if any(row.exhibition_id!=first.exhibition_id or row.hall_number!=first.hall_number for row in booths): raise HTTPException(status_code=409,detail="Adjacent booths must belong to the same exhibition and hall")
    if any(row.availability_status!="Available" or row.booking_status!="Available" or row.is_archived for row in booths): raise HTTPException(status_code=409,detail="Only available, unarchived booths without bookings can be merged")
    if db.query(BoothBooking).filter(BoothBooking.booth_id.in_(payload.booth_ids),BoothBooking.status.in_(ACTIVE_BOOKING_STATUSES)).first(): raise HTTPException(status_code=409,detail="A selected booth has an active reservation or booking")
    if any(row.category_id!=first.category_id or money(row.price_per_sqm)!=money(first.price_per_sqm) or money(row.gst_rate)!=money(first.gst_rate) for row in booths): raise HTTPException(status_code=409,detail="Adjacent booths must have the same category, price per sq. m., and GST rate")
    ensure_adjacent_booths(booths)
    equal_lengths=len({money(row.length) for row in booths})==1;equal_widths=len({money(row.width) for row in booths})==1
    if not equal_lengths and not equal_widths: raise HTTPException(status_code=409,detail="Adjacent booths must have equal lengths or equal widths so their edges align")
    area=sum((Decimal(row.area) for row in booths),Decimal(0))
    width=sum((Decimal(row.width) for row in booths),Decimal(0)) if equal_lengths else Decimal(first.width)
    length=Decimal(first.length) if equal_lengths else sum((Decimal(row.length) for row in booths),Decimal(0))
    discount=sum((Decimal(row.discount) for row in booths),Decimal(0));total,gst,final=pricing(area,first.price_per_sqm,discount,first.gst_rate)
    merged=Booth(exhibition_id=first.exhibition_id,hall_number=first.hall_number,booth_number=payload.booth_number,category_id=first.category_id,area=area,width=width,length=length,price_per_sqm=first.price_per_sqm,total_price=total,gst_rate=first.gst_rate,gst_amount=gst,discount=discount,final_price=final,availability_status="Available",booking_status="Available")
    db.add(merged)
    try: db.flush()
    except IntegrityError: db.rollback();raise HTTPException(status_code=409,detail="Merged booth number already exists")
    merged.booth_code=f"BOOTH-{merged.id:06d}"
    for row in booths: row.availability_status="Completed";row.booking_status="Completed";row.is_archived=True;row.parent_booth_id=merged.id;audit(db,row,user,"merged_into",{"booth":merged.booth_code})
    audit(db,merged,user,"created_from_merge",{"booths":[row.booth_code for row in booths]});db.commit();db.refresh(merged);return serialize(merged)


@router.post("/{booth_id}/split",status_code=status.HTTP_201_CREATED)
def split_booth(booth_id:int,payload:SplitPayload,user:User=Depends(require_role(MANAGERS)),db:Session=Depends(get_db)):
    booth=get_booth(db,booth_id)
    if booth.availability_status!="Available": raise HTTPException(status_code=409,detail="Only available booths can be split")
    if money(sum((part.area for part in payload.parts),Decimal(0)))!=money(booth.area): raise HTTPException(status_code=422,detail="Split booth areas must equal the original booth area")
    created=[]
    try:
        for part in payload.parts:
            total,gst,final=pricing(part.area,booth.price_per_sqm,0,booth.gst_rate);child=Booth(exhibition_id=booth.exhibition_id,hall_number=booth.hall_number,booth_number=part.booth_number,category_id=booth.category_id,area=part.area,width=part.width,length=part.length,price_per_sqm=booth.price_per_sqm,total_price=total,gst_rate=booth.gst_rate,gst_amount=gst,discount=0,final_price=final,availability_status="Available",booking_status="Available",parent_booth_id=booth.id);db.add(child);db.flush();child.booth_code=f"BOOTH-{child.id:06d}";audit(db,child,user,"created_from_split",{"parent":booth.booth_code});created.append(child)
        booth.availability_status="Completed";booth.booking_status="Completed";booth.is_archived=True;audit(db,booth,user,"split",{"children":[row.booth_code for row in created]});db.commit()
    except IntegrityError: db.rollback();raise HTTPException(status_code=409,detail="A split booth number already exists")
    return {"created":[serialize(row) for row in created]}


@router.post("/{booth_id}/attachments",status_code=status.HTTP_201_CREATED)
async def upload_attachment(booth_id:int,category:str=Query(pattern="^(Booth Image|Floor Plan)$"),attachment:UploadFile=File(...),user:User=Depends(require_role(MANAGERS)),db:Session=Depends(get_db)):
    booth=get_booth(db,booth_id)
    if attachment.content_type not in ALLOWED: raise HTTPException(status_code=415,detail="Use PDF, JPG, PNG, or WebP files")
    content=await attachment.read()
    if not content or len(content)>10*1024*1024: raise HTTPException(status_code=413,detail="File must be between 1 byte and 10 MB")
    FILES.mkdir(parents=True,exist_ok=True);suffix=Path(attachment.filename or "file").suffix.lower();stored=f"{booth.id}-{uuid.uuid4().hex}{suffix}";(FILES/stored).write_bytes(content)
    row=BoothAttachment(booth_id=booth.id,exhibition_id=booth.exhibition_id,uploaded_by=user.id,category=category,original_name=Path(attachment.filename or "file").name,stored_name=stored,content_type=attachment.content_type,size_bytes=len(content));db.add(row);db.flush()
    register_external_document(db,source_kind="booth_attachment",source_id=row.id,source_path=FILES/stored,
        original_name=row.original_name,content_type=row.content_type,size_bytes=row.size_bytes,
        uploaded_by=user.id,related_module="Booth",related_record_id=booth.id,
        document_type="Booth Design",client_id=booth.assigned_client_id)
    audit(db,booth,user,"attachment_uploaded",{"category":category,"name":row.original_name});db.commit();db.refresh(row);return {"id":row.id,"name":row.original_name,"category":row.category,"content_type":row.content_type}


@router.get("/{booth_id}/attachments/{attachment_id}/download")
def download_attachment(booth_id:int,attachment_id:int,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    get_booth(db,booth_id);row=db.query(BoothAttachment).filter_by(id=attachment_id,booth_id=booth_id).first()
    if not row or not (FILES/row.stored_name).exists(): raise HTTPException(status_code=404,detail="File not found")
    return FileResponse(FILES/row.stored_name,media_type=row.content_type,filename=row.original_name)


@router.delete("/{booth_id}/attachments/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_attachment(booth_id:int,attachment_id:int,user:User=Depends(require_role(MANAGERS)),db:Session=Depends(get_db)):
    booth=get_booth(db,booth_id)
    row=db.query(BoothAttachment).filter_by(id=attachment_id,booth_id=booth_id).first()
    if not row: raise HTTPException(status_code=404,detail="Attachment not found")
    name=row.original_name;category=row.category;path=FILES/row.stored_name
    archive_external_document(db,"booth_attachment",row.id)
    db.delete(row);audit(db,booth,user,"attachment_removed",{"category":category,"name":name});db.commit()
    if path.exists(): path.unlink()
