import uuid
from datetime import date, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, EmailStr, Field, model_validator
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_role
from app.document_service import register_external_document
from app.models import (Booth, BoothBooking, Client, Exhibition, ExhibitionAttachment,
                        ExhibitionExhibitor, ExhibitionRegistration, User)
from app.config import data_path
from app.storage import delete as delete_file, exists, file_response, write_bytes

router = APIRouter(prefix="/api/exhibitions", tags=["Exhibition Management"])
FILES = data_path("exhibition_uploads")
STORAGE_NAMESPACE = "exhibition_uploads"
ALLOWED_FILES = {"application/pdf", "image/jpeg", "image/png", "image/webp"}
ROLES = ["Sales Manager", "Sales Executive"]


class ExhibitionPayload(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    industry: str = Field(min_length=1)
    organizer: str = Field(min_length=1)
    venue: str = Field(min_length=1)
    city: str = Field(min_length=1)
    state: str = Field(min_length=1)
    country: str = Field(min_length=1)
    hall_number: str = Field(min_length=1)
    start_date: date
    end_date: date
    registration_deadline: date
    description: str = Field(min_length=1)

    @model_validator(mode="after")
    def valid_dates(self):
        if self.end_date <= self.start_date:
            raise ValueError("End date must be after start date")
        if self.registration_deadline > self.start_date:
            raise ValueError("Registration deadline cannot be after the start date")
        return self


class ExhibitorPayload(BaseModel):
    client_id: int | None = None
    company_name: str = Field(min_length=1)
    contact_person: str | None = None
    email: EmailStr | None = None
    stand_number: str | None = None


class RegistrationPayload(BaseModel):
    client_id: int | None = None
    attendee_name: str = Field(min_length=1)
    attendee_email: EmailStr


def computed_status(item: Exhibition):
    if item.status == "Cancelled":
        return "Cancelled"
    today = date.today()
    if item.start_date > today:
        return "Upcoming"
    if item.end_date < today:
        return "Completed"
    return "Ongoing"


def serialize(item: Exhibition, db: Session):
    return {
        "id": item.id, "exhibition_id": item.exhibition_code or f"EXH-{item.id:06d}",
        "name": item.name, "industry": item.industry, "organizer": item.organizer,
        "venue": item.venue or item.location, "city": item.city, "state": item.state, "country": item.country,
        "hall_number": item.hall_number, "start_date": item.start_date, "end_date": item.end_date,
        "registration_deadline": item.registration_deadline, "status": computed_status(item),
        "description": item.description, "is_archived": item.is_archived,
        "exhibitor_count": db.query(ExhibitionExhibitor).filter_by(exhibition_id=item.id).count(),
        "registration_count": db.query(ExhibitionRegistration).filter_by(exhibition_id=item.id).count(),
    }


def get_item(db: Session, exhibition_id: int):
    item = db.query(Exhibition).filter_by(id=exhibition_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Exhibition not found")
    return item


@router.get("")
def list_exhibitions(search: str | None = None, exhibition_status: str | None = Query(default=None, alias="status"), archived: bool = False,
                     user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    query = db.query(Exhibition)
    if archived:
        query = query.filter(Exhibition.is_archived.is_(True))
    elif not search:
        query = query.filter(Exhibition.is_archived.is_(False))
    if search:
        value = f"%{search.strip()}%"
        query = query.filter(or_(Exhibition.exhibition_code.ilike(value), Exhibition.name.ilike(value), Exhibition.industry.ilike(value), Exhibition.organizer.ilike(value), Exhibition.city.ilike(value), Exhibition.state.ilike(value), Exhibition.country.ilike(value)))
    rows = query.order_by(Exhibition.start_date.desc()).all()
    result = [serialize(item, db) for item in rows]
    return [item for item in result if not exhibition_status or item["status"] == exhibition_status]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_exhibition(payload: ExhibitionPayload, manager: User = Depends(require_role(["Sales Manager"])), db: Session = Depends(get_db)):
    if db.query(Exhibition).filter(Exhibition.name.ilike(payload.name.strip())).first():
        raise HTTPException(status_code=409, detail="An exhibition with this name already exists")
    item = Exhibition(**payload.model_dump(), location=payload.venue, status="Upcoming", created_by=manager.id)
    db.add(item); db.flush(); item.exhibition_code = f"EXH-{item.id:06d}"; db.commit(); db.refresh(item)
    return serialize(item, db)


@router.get("/{exhibition_id}")
def exhibition_detail(exhibition_id: int, user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    item = get_item(db, exhibition_id); result = serialize(item, db)
    result["attachments"] = [{"id": row.id, "name": row.original_name, "category": row.category, "content_type": row.content_type, "created_at": row.created_at} for row in db.query(ExhibitionAttachment).filter_by(exhibition_id=item.id).order_by(ExhibitionAttachment.created_at.desc()).all()]
    result["exhibitors"] = [{"id": row.id, "client_id": row.client_id, "company_name": row.company_name, "contact_person": row.contact_person, "email": row.email, "stand_number": row.stand_number, "status": row.status} for row in db.query(ExhibitionExhibitor).filter_by(exhibition_id=item.id).order_by(ExhibitionExhibitor.created_at.desc()).all()]
    result["registrations"] = [{"id": row.id, "client_id": row.client_id, "attendee_name": row.attendee_name, "attendee_email": row.attendee_email, "booking_reference": row.booking_reference, "status": row.status, "registered_at": row.registered_at} for row in db.query(ExhibitionRegistration).filter_by(exhibition_id=item.id).order_by(ExhibitionRegistration.registered_at.desc()).all()]
    return result


@router.patch("/{exhibition_id}")
@router.put("/{exhibition_id}", include_in_schema=False)
def update_exhibition(exhibition_id: int, payload: ExhibitionPayload, manager: User = Depends(require_role(["Sales Manager"])), db: Session = Depends(get_db)):
    item = get_item(db, exhibition_id)
    duplicate = db.query(Exhibition).filter(Exhibition.name.ilike(payload.name.strip()), Exhibition.id != item.id).first()
    if duplicate: raise HTTPException(status_code=409, detail="An exhibition with this name already exists")
    for key, value in payload.model_dump().items(): setattr(item, key, value)
    item.location = payload.venue; item.updated_at = datetime.utcnow(); db.commit(); db.refresh(item)
    return serialize(item, db)


@router.post("/{exhibition_id}/cancel")
def cancel_exhibition(exhibition_id: int, manager: User = Depends(require_role(["Sales Manager"])), db: Session = Depends(get_db)):
    item = get_item(db, exhibition_id); item.status = "Cancelled"; db.commit(); return serialize(item, db)


@router.post("/{exhibition_id}/archive")
def archive_exhibition(exhibition_id: int, manager: User = Depends(require_role(["Sales Manager"])), db: Session = Depends(get_db)):
    item = get_item(db, exhibition_id); item.is_archived = True; item.archived_at = datetime.utcnow(); db.commit(); return serialize(item, db)


@router.post("/{exhibition_id}/restore")
def restore_exhibition(exhibition_id: int, manager: User = Depends(require_role(["Sales Manager"])), db: Session = Depends(get_db)):
    item = get_item(db, exhibition_id); item.is_archived = False; item.archived_at = None; db.commit(); return serialize(item, db)


@router.delete("/{exhibition_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_exhibition(exhibition_id: int, manager: User = Depends(require_role(["Sales Manager"])), db: Session = Depends(get_db)):
    item = get_item(db, exhibition_id)
    if db.query(ExhibitionRegistration).filter_by(exhibition_id=item.id).count() or db.query(BoothBooking).join(Booth).filter(Booth.exhibition_id == item.id).count():
        raise HTTPException(status_code=409, detail="Exhibitions with bookings cannot be deleted")
    db.query(ExhibitionExhibitor).filter_by(exhibition_id=item.id).delete()
    for row in db.query(ExhibitionAttachment).filter_by(exhibition_id=item.id).all():
        delete_file(STORAGE_NAMESPACE, row.stored_name)
        db.delete(row)
    db.delete(item); db.commit()


@router.post("/{exhibition_id}/exhibitors", status_code=status.HTTP_201_CREATED)
def add_exhibitor(exhibition_id: int, payload: ExhibitorPayload, manager: User = Depends(require_role(["Sales Manager"])), db: Session = Depends(get_db)):
    item = get_item(db, exhibition_id)
    if item.status == "Cancelled" or item.is_archived:
        raise HTTPException(status_code=409, detail="Exhibitors cannot be added to a cancelled or archived exhibition")
    if payload.client_id and not db.query(Client).filter_by(id=payload.client_id).first(): raise HTTPException(status_code=404, detail="Client not found")
    row = ExhibitionExhibitor(exhibition_id=item.id, **payload.model_dump()); db.add(row); db.commit(); db.refresh(row)
    return {"id": row.id, **payload.model_dump(), "status": row.status}


@router.post("/{exhibition_id}/registrations", status_code=status.HTTP_201_CREATED)
def add_registration(exhibition_id: int, payload: RegistrationPayload, user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    item = get_item(db, exhibition_id)
    if item.status == "Cancelled" or item.is_archived: raise HTTPException(status_code=409, detail="Registration is closed for this exhibition")
    if item.registration_deadline and date.today() > item.registration_deadline: raise HTTPException(status_code=409, detail="Registration deadline has passed")
    if payload.client_id and not db.query(Client).filter_by(id=payload.client_id).first(): raise HTTPException(status_code=404, detail="Client not found")
    row = ExhibitionRegistration(exhibition_id=item.id, attendee_email=str(payload.attendee_email).lower(), attendee_name=payload.attendee_name, client_id=payload.client_id)
    db.add(row); db.flush(); row.booking_reference = f"BOOK-{row.id:07d}"; db.commit(); db.refresh(row)
    return {"id": row.id, "booking_reference": row.booking_reference, "status": row.status}


@router.post("/{exhibition_id}/attachments", status_code=status.HTTP_201_CREATED)
async def upload_attachment(exhibition_id: int, category: str = Query(pattern="^(Brochure|Floor Plan)$"), attachment: UploadFile = File(...), manager: User = Depends(require_role(["Sales Manager"])), db: Session = Depends(get_db)):
    item = get_item(db, exhibition_id)
    if attachment.content_type not in ALLOWED_FILES: raise HTTPException(status_code=415, detail="Use PDF, JPG, PNG, or WebP files")
    content = await attachment.read()
    if not content or len(content) > 10 * 1024 * 1024: raise HTTPException(status_code=413, detail="File must be between 1 byte and 10 MB")
    suffix = Path(attachment.filename or "file").suffix.lower(); stored = f"{item.id}-{uuid.uuid4().hex}{suffix}"; write_bytes(STORAGE_NAMESPACE, stored, content, attachment.content_type)
    row = ExhibitionAttachment(exhibition_id=item.id, uploaded_by=manager.id, category=category, original_name=Path(attachment.filename or "file").name, stored_name=stored, content_type=attachment.content_type, size_bytes=len(content)); db.add(row); db.flush()
    register_external_document(db, source_kind="exhibition_attachment", source_id=row.id,
        source_path=FILES / stored, original_name=row.original_name,
        content_type=row.content_type, size_bytes=row.size_bytes, uploaded_by=manager.id,
        related_module="Exhibition", related_record_id=item.id,
        document_type="Brochure" if category == "Brochure" else "Booth Design")
    db.commit(); db.refresh(row)
    return {"id": row.id, "name": row.original_name, "category": row.category}


@router.get("/{exhibition_id}/attachments/{attachment_id}/download")
def download_attachment(exhibition_id: int, attachment_id: int, user: User = Depends(require_role(ROLES)), db: Session = Depends(get_db)):
    get_item(db, exhibition_id); row = db.query(ExhibitionAttachment).filter_by(id=attachment_id, exhibition_id=exhibition_id).first()
    if not row or not exists(STORAGE_NAMESPACE, row.stored_name): raise HTTPException(status_code=404, detail="File not found")
    return file_response(STORAGE_NAMESPACE, row.stored_name, row.content_type, row.original_name)
