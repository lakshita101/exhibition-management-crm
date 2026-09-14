import json
import re
import textwrap
import uuid
import zipfile
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from datetime import date, timedelta
from xml.sax.saxutils import escape
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_role
from app.document_service import register_external_document
from app.routers.notifications import create_notification
from app.models import Client, ClientQuotation, DesignRequest, Invoice, Lead, LeadActivity, LeadAttachment, LeadAuditLog, LeadFollowUp, User
from app.schemas import ActivityCreate, FollowUpComplete, FollowUpCreate, LeadAssignment, LeadCreate, LeadResponse, LeadUpdate
from app.config import business_today, data_path
from app.storage import delete as delete_file, exists, file_response, write_bytes

router = APIRouter(prefix="/api/leads", tags=["Lead Management"])

LEAD_SOURCES = {"Website", "Walk-in", "Referral", "LinkedIn", "Facebook", "Instagram", "Email Campaign", "Telephone", "Trade Show", "Existing Client"}
LEAD_STATUSES = {"New", "Assigned", "Contacted", "Follow-up", "Meeting Scheduled", "Brief", "Design Request", "Design Approved", "Negotiation", "Won", "Lost"}
PRIORITIES = {"Low", "Medium", "High", "Urgent"}
STATUS_TRANSITIONS = {
    "New": {"Assigned", "Lost"}, "Assigned": {"Contacted", "Lost"},
    "Contacted": {"Follow-up", "Meeting Scheduled", "Lost"}, "Follow-up": {"Meeting Scheduled", "Lost"},
    "Meeting Scheduled": {"Brief", "Lost"}, "Brief": {"Design Request", "Lost"}, "Design Request": {"Lost"}, "Design Approved": {"Negotiation", "Lost"},
    "Negotiation": {"Won", "Lost"}, "Won": set(), "Lost": set(), "Converted": set(),
    "Active": {"Contacted", "Follow-up", "Lost"},
}
ATTACHMENTS_DIRECTORY = data_path("lead_uploads")
STORAGE_NAMESPACE = "lead_uploads"
ALLOWED_ATTACHMENTS = {"application/pdf", "image/jpeg", "image/png", "image/webp", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


class LeadBriefPayload(BaseModel):
    open_sides: int = Field(ge=1, le=4)
    design_requirements: str = Field(min_length=1)
    branding_requirements: str | None = None
    budget: float | None = Field(default=None, ge=0)
    required_delivery_date: date
    client_objectives: str = Field(min_length=1)
    brand_guidelines: str | None = None
    product_information: str | None = None
    counters: int = Field(default=0, ge=0)
    meeting_rooms: int = Field(default=0, ge=0)
    storage_requirements: str | None = None
    display_units: int = Field(default=0, ge=0)
    tv_led_requirements: str | None = None
    reception_desk: bool = False
    lighting_requirements: str | None = None
    furniture_requirements: str | None = None
    special_structures: str | None = None
    previous_booth_references: str | None = None

    @field_validator("required_delivery_date")
    @classmethod
    def delivery_date_cannot_be_in_the_past(cls, value):
        if value < business_today():
            raise ValueError("Required delivery date must be today or a future date")
        return value


def normalize_mobile(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def audit(db: Session, lead: Lead, actor: User, action: str, changes=None):
    db.add(LeadAuditLog(lead_id=lead.id, actor_id=actor.id, action=action, changes=json.dumps(changes, default=str) if changes else None))


def serialize(lead: Lead) -> LeadResponse:
    return LeadResponse(
        id=lead.id, lead_id=lead.lead_code, company_name=lead.company_name,
        contact_person=lead.contact_person, email=lead.email, mobile_number=lead.phone,
        country=lead.country, city=lead.city, industry=lead.industry, lead_source=lead.source,
        assigned_executive=lead.assignee.name if lead.assignee else None, assigned_executive_id=lead.assigned_to,
        priority=lead.priority, status=lead.status, expected_revenue=float(lead.expected_revenue or 0),
        follow_up_date=lead.follow_up_date, notes=lead.notes, exhibition=lead.exhibition,
        is_archived=lead.is_archived, created_at=lead.created_at,
    )


def owned_lead(db: Session, lead_id: int, executive: User) -> Lead:
    lead = db.query(Lead).filter(Lead.id == lead_id, or_(Lead.assigned_to == executive.id, Lead.assigned_to.is_(None))).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    return lead


def validate_values(source=None, lead_status=None, priority=None):
    if source is not None and source not in LEAD_SOURCES:
        raise HTTPException(status_code=422, detail="Invalid lead source")
    if lead_status is not None and lead_status not in LEAD_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid lead status")
    if priority is not None and priority not in PRIORITIES:
        raise HTTPException(status_code=422, detail="Invalid priority")


def duplicate_mobile(db: Session, mobile: str | None, exclude_id: int | None = None) -> Lead | None:
    normalized = normalize_mobile(mobile)
    if not normalized:
        return None
    query = db.query(Lead).filter(Lead.phone.isnot(None))
    if exclude_id:
        query = query.filter(Lead.id != exclude_id)
    return next((lead for lead in query.all() if normalize_mobile(lead.phone) == normalized), None)


def convert_won_lead(db: Session, lead: Lead, executive: User) -> Client:
    existing = db.query(Client).filter(Client.converted_from_lead_id == lead.id).first()
    if existing:
        lead.status = "Converted"
        return existing
    if lead.email and db.query(Client).filter(func.lower(Client.email) == lead.email.lower()).first():
        raise HTTPException(status_code=409, detail="A client with this email already exists")
    client = Client(company_name=lead.company_name, client_type="Design Client", workflow_stage="Design Approved", contact_person=lead.contact_person, email=lead.email,
                    phone=lead.phone, industry=lead.industry, country=lead.country, city=lead.city,
                    address=", ".join(value for value in (lead.city, lead.country) if value),
                    status="Active", exhibition=lead.exhibition, assigned_to=lead.assigned_to or executive.id,
                    converted_from_lead_id=lead.id)
    db.add(client); db.flush()
    client.client_code = f"CLIENT-{client.id:06d}"
    lead.status = "Converted"
    db.add(LeadActivity(lead_id=lead.id, actor_id=executive.id, activity_type="Conversion", description=f"Won lead automatically converted to client #{client.id}"))
    audit(db, lead, executive, "converted", {"client_id": client.id, "automatic": True})
    return client


@router.get("", response_model=list[LeadResponse])
def list_leads(
    search: str | None = None, lead_status: str | None = Query(default=None, alias="status"),
    source: str | None = None, priority: str | None = None, archived: bool = False,
    executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db),
):
    query = db.query(Lead).filter(or_(Lead.assigned_to == executive.id, Lead.assigned_to.is_(None)))
    if archived:
        query = query.filter(Lead.is_archived.is_(True))
    elif not search:
        query = query.filter(Lead.is_archived.is_(False))
    if search:
        pattern = f"%{search.strip()}%"
        query = query.filter(or_(Lead.lead_code.ilike(pattern), Lead.company_name.ilike(pattern), Lead.contact_person.ilike(pattern), Lead.email.ilike(pattern), Lead.phone.ilike(pattern)))
    if lead_status:
        query = query.filter(Lead.status == lead_status)
    if source:
        query = query.filter(Lead.source == source)
    if priority:
        query = query.filter(Lead.priority == priority)
    return [serialize(lead) for lead in query.order_by(Lead.follow_up_date.is_(None), Lead.follow_up_date, Lead.created_at.desc()).limit(500).all()]


@router.post("", response_model=LeadResponse, status_code=status.HTTP_201_CREATED)
def create_lead(payload: LeadCreate, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    validate_values(payload.lead_source, payload.status, payload.priority)
    if payload.status != "New":
        raise HTTPException(status_code=422, detail="New leads must begin with New status")
    email = str(payload.email).strip().lower() if payload.email else None
    if email and db.query(Lead).filter(func.lower(Lead.email) == email).first():
        raise HTTPException(status_code=409, detail="A lead with this email already exists")
    mobile_match = duplicate_mobile(db, payload.mobile_number)
    if mobile_match and not payload.allow_duplicate_mobile:
        raise HTTPException(status_code=409, detail={"code": "DUPLICATE_MOBILE", "message": "A lead with this mobile number already exists", "lead_id": mobile_match.lead_code})
    # A lead created from the Sales Executive workspace always belongs to the
    # authenticated creator. Reassignment is a separate, audited workflow and
    # must not be smuggled into lead creation through a submitted user ID.
    assigned_user = executive
    lead = Lead(
        company_name=payload.company_name.strip(), contact_person=payload.contact_person, email=email,
        phone=payload.mobile_number, country=payload.country, city=payload.city, industry=payload.industry,
        source=payload.lead_source, assigned_to=executive.id, created_by=executive.id, priority=payload.priority,
        status="Assigned", expected_revenue=payload.expected_revenue, follow_up_date=payload.follow_up_date,
        notes=payload.notes, exhibition=payload.exhibition, is_archived=False,
    )
    db.add(lead)
    db.flush()
    lead.lead_code = f"LEAD-{lead.id:06d}"
    assignment_text = f"assigned to {assigned_user.name}"
    db.add(LeadActivity(lead_id=lead.id, actor_id=executive.id, activity_type="Lead Created", description=f"Lead created by {executive.name}; {assignment_text}. Notes: {lead.notes}"))
    db.add(LeadActivity(lead_id=lead.id, actor_id=executive.id, activity_type="Assignment", description=f"Assigned to {assigned_user.name}"))
    create_notification(db, assigned_user.id, "New Lead Assigned", f"New lead assigned: {lead.company_name}",
                        f"{lead.lead_code} was created and assigned to you by {executive.name}.", "Lead", lead.id,
                        "/leads", f"lead-created-assigned:{lead.id}:{assigned_user.id}")
    audit(db, lead, executive, "created", {"created_by": executive.id, "assigned_to": lead.assigned_to, "mobile_duplicate_override": bool(mobile_match)})
    db.commit(); db.refresh(lead)
    return serialize(lead)


@router.get("/reminders/today")
def reminders(executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    now = datetime.now()
    rows = db.query(LeadFollowUp).join(Lead).filter(LeadFollowUp.executive_id == executive.id, LeadFollowUp.is_completed.is_(False), Lead.is_archived.is_(False)).order_by(LeadFollowUp.due_at).all()
    return [{"id": row.id, "lead_id": row.lead.lead_code, "company_name": row.lead.company_name, "due_at": row.due_at, "overdue": row.due_at < now, "notes": row.notes} for row in rows]


@router.get("/options/executives")
def executive_options(executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    rows = db.query(User).filter(User.role.has(name="Sales Executive"), User.is_active.is_(True)).order_by(User.name).all()
    return [{"id": row.id, "name": row.name} for row in rows]


@router.get("/duplicates/check")
def check_duplicates(email: str | None = None, mobile: str | None = None, exclude_id: int | None = None, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    email_query = db.query(Lead).filter(func.lower(Lead.email) == email.strip().lower()) if email else None
    if email_query is not None and exclude_id:
        email_query = email_query.filter(Lead.id != exclude_id)
    email_match = email_query.first() if email_query is not None else None
    mobile_match = duplicate_mobile(db, mobile, exclude_id)
    return {
        "duplicate_email": bool(email_match), "duplicate_mobile": bool(mobile_match),
        "email_lead_id": email_match.lead_code if email_match and email_match.assigned_to == executive.id else None,
        "mobile_lead_id": mobile_match.lead_code if mobile_match and mobile_match.assigned_to == executive.id else None,
    }


def build_xlsx(rows: list[list[object]]) -> BytesIO:
    def cell(value, row_index, column_index):
        letters = ""
        number = column_index
        while number:
            number, remainder = divmod(number - 1, 26)
            letters = chr(65 + remainder) + letters
        text = escape("" if value is None else str(value))
        return f'<c r="{letters}{row_index}" t="inlineStr"><is><t>{text}</t></is></c>'
    sheet_rows = "".join(f'<row r="{index}">{"".join(cell(value, index, column) for column, value in enumerate(row, 1))}</row>' for index, row in enumerate(rows, 1))
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        archive.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        archive.writestr("xl/workbook.xml", '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Leads" sheetId="1" r:id="rId1"/></sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        archive.writestr("xl/worksheets/sheet1.xml", f'<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{sheet_rows}</sheetData></worksheet>')
    output.seek(0)
    return output


@router.get("/export/xlsx")
def export_leads(executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    leads = db.query(Lead).filter(Lead.assigned_to == executive.id).order_by(Lead.created_at.desc()).all()
    headers = ["Lead ID", "Company", "Contact", "Email", "Mobile", "Country", "City", "Industry", "Source", "Assigned Executive", "Priority", "Status", "Expected Revenue", "Follow-up", "Exhibition", "Notes"]
    rows = [headers] + [[lead.lead_code, lead.company_name, lead.contact_person, lead.email, lead.phone, lead.country, lead.city, lead.industry, lead.source, executive.name, lead.priority, lead.status, lead.expected_revenue, lead.follow_up_date, lead.exhibition, lead.notes] for lead in leads]
    filename = f"my-leads-{datetime.now().strftime('%Y%m%d-%H%M')}.xlsx"
    return StreamingResponse(build_xlsx(rows), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def read_xlsx(content: bytes) -> list[list[str]]:
    namespace = {"x": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(BytesIO(content)) as archive:
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ElementTree.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = ["".join(node.text or "" for node in item.findall(".//x:t", namespace)) for item in root.findall("x:si", namespace)]
        sheet = ElementTree.fromstring(archive.read("xl/worksheets/sheet1.xml"))
        rows = []
        for row in sheet.findall(".//x:row", namespace):
            values, current_column = [], 0
            for cell in row.findall("x:c", namespace):
                reference = cell.attrib.get("r", "A1")
                letters = "".join(character for character in reference if character.isalpha())
                column = 0
                for character in letters:
                    column = column * 26 + ord(character.upper()) - 64
                while current_column + 1 < column:
                    values.append(""); current_column += 1
                cell_type = cell.attrib.get("t")
                if cell_type == "inlineStr":
                    value = "".join(node.text or "" for node in cell.findall(".//x:t", namespace))
                else:
                    node = cell.find("x:v", namespace); raw = node.text if node is not None else ""
                    value = shared[int(raw)] if cell_type == "s" and raw else raw
                values.append(value); current_column = column
            rows.append(values)
        return rows


def parse_import_date(value: str) -> datetime:
    value = value.strip().replace("Z", "+00:00")
    try:
        numeric = float(value)
        if numeric > 1:
            return datetime(1899, 12, 30) + timedelta(days=numeric)
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        for pattern in ("%m/%d/%Y %H:%M", "%m/%d/%Y %I:%M %p", "%d/%m/%Y %H:%M", "%Y-%m-%d %H:%M"):
            try:
                return datetime.strptime(value, pattern)
            except ValueError:
                continue
    raise ValueError("Follow-up must be a valid future date and time")


@router.post("/import/xlsx")
async def import_leads(file: UploadFile = File(...), executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(status_code=415, detail="Upload an XLSX workbook")
    content = await file.read()
    if not content or len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Workbook must be between 1 byte and 10 MB")
    try:
        rows = read_xlsx(content)
    except (KeyError, zipfile.BadZipFile, ElementTree.ParseError, ValueError):
        raise HTTPException(status_code=422, detail="The workbook could not be read")
    if len(rows) < 2:
        raise HTTPException(status_code=422, detail="The workbook contains no lead rows")
    header_aliases = {"company name": "company", "company_name": "company", "contact person": "contact", "contact_person": "contact", "phone": "mobile", "mobile number": "mobile", "lead source": "source", "follow up date": "follow-up", "follow_up_date": "follow-up", "expected_revenue": "expected revenue"}
    header = {}
    for index, value in enumerate(rows[0]):
        normalized = value.strip().lower()
        header[header_aliases.get(normalized, normalized)] = index
    required = {"company", "contact", "email", "mobile", "country", "city", "industry", "source", "priority", "status", "expected revenue", "follow-up", "notes"}
    missing = sorted(required - set(header))
    if missing:
        raise HTTPException(status_code=422, detail=f"Missing columns: {', '.join(missing)}")
    imported, errors = 0, []
    for row_number, row in enumerate(rows[1:], 2):
        get = lambda name: row[header[name]].strip() if name in header and header[name] < len(row) else ""
        try:
            follow_up = parse_import_date(get("follow-up"))
            source_aliases = {"exhibition": "Trade Show", "trade show/exhibition": "Trade Show", "phone": "Telephone", "walk in": "Walk-in"}
            source = source_aliases.get(get("source").lower(), get("source"))
            imported_status = get("status")
            if imported_status not in LEAD_STATUSES:
                raise ValueError(f"Invalid lead status: {imported_status}")
            payload = LeadCreate(company_name=get("company"), contact_person=get("contact"), email=get("email"), mobile_number=get("mobile"), country=get("country"), city=get("city"), industry=get("industry"), lead_source=source, priority=get("priority"), status="New", expected_revenue=float(get("expected revenue")), follow_up_date=follow_up, exhibition=get("exhibition"), notes=get("notes"))
            created = create_lead(payload, executive, db)
            if imported_status != "New":
                lead = owned_lead(db, created.id, executive)
                lead.status = imported_status
                db.add(LeadActivity(lead_id=lead.id, actor_id=executive.id, activity_type="Import", description=f"Imported with {imported_status} status"))
                audit(db, lead, executive, "imported_status", {"status": imported_status})
                if imported_status == "Won":
                    convert_won_lead(db, lead, executive)
                db.commit()
            imported += 1
        except Exception as error:
            detail = error.detail if isinstance(error, HTTPException) else str(error)
            errors.append({"row": row_number, "error": detail})
    return {"imported": imported, "failed": len(errors), "errors": errors[:50]}


@router.get("/{lead_id}", response_model=LeadResponse)
def get_lead(lead_id: int, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    lead = owned_lead(db, lead_id, executive)
    result = serialize(lead)
    request = db.query(DesignRequest).filter_by(lead_id=lead.id).first()
    if request:
        result.design_request_id = request.id
        result.design_stage = request.current_stage
    client = db.query(Client).filter_by(converted_from_lead_id=lead.id).first()
    if client:
        result.client_id = client.id
        result.client_workflow_stage = client.workflow_stage
        quote_query = db.query(ClientQuotation).filter_by(client_id=client.id)
        if request:
            quote_query = quote_query.filter(ClientQuotation.design_request_id == request.id)
        quote = quote_query.order_by(ClientQuotation.id.desc()).first()
        if quote:
            result.quotation_id = quote.id
            result.quotation_number = quote.quotation_number
            result.quotation_status = quote.status
            invoice = db.query(Invoice).filter_by(quotation_id=quote.id).order_by(Invoice.id.desc()).first()
            if invoice:
                from app.routers.invoices import payment_status
                result.invoice_id = invoice.id
                result.invoice_number = invoice.invoice_number
                result.invoice_status = invoice.status
                result.payment_status = payment_status(db, invoice)
                result.amount_paid = float(invoice.paid_amount or 0)
                result.balance_due = float(invoice.balance_due or 0)
    return result


@router.post("/{lead_id}/assign", response_model=LeadResponse)
def assign_lead(lead_id: int, payload: LeadAssignment, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    lead = owned_lead(db, lead_id, executive)
    assigned_user = None
    if payload.executive_id is not None:
        assigned_user = db.query(User).filter(User.id == payload.executive_id, User.role.has(name="Sales Executive"), User.is_active.is_(True)).first()
        if not assigned_user:
            raise HTTPException(status_code=422, detail="Assigned executive is invalid")
    previous = lead.assignee.name if lead.assignee else "Unassigned"
    lead.assigned_to = assigned_user.id if assigned_user else None
    if assigned_user and lead.status == "New":
        lead.status = "Assigned"
    current = assigned_user.name if assigned_user else "Unassigned"
    db.add(LeadActivity(lead_id=lead.id, actor_id=executive.id, activity_type="Assignment", description=f"Assignment changed from {previous} to {current}"))
    audit(db, lead, executive, "assigned", {"from": previous, "to": current})
    if assigned_user:
        create_notification(db, assigned_user.id, "New Lead Assigned", f"New lead assigned: {lead.company_name}",
                            f"{lead.lead_code} has been assigned to you by {executive.name}.", "Lead", lead.id,
                            "/leads", f"lead-assigned:{lead.id}:{assigned_user.id}:{datetime.utcnow().isoformat()}")
    db.commit(); db.refresh(lead)
    return serialize(lead)


@router.patch("/{lead_id}", response_model=LeadResponse)
@router.put("/{lead_id}", response_model=LeadResponse, include_in_schema=False)
def update_lead(lead_id: int, payload: LeadUpdate, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    lead = owned_lead(db, lead_id, executive)
    changes = payload.model_dump(exclude_unset=True, exclude={"allow_duplicate_mobile"})
    validate_values(changes.get("lead_source"), changes.get("status"), changes.get("priority"))
    requested_status = changes.get("status")
    if requested_status and requested_status != lead.status and requested_status not in STATUS_TRANSITIONS.get(lead.status, set()):
        raise HTTPException(status_code=409, detail=f"Lead cannot move from {lead.status} to {requested_status}")
    if "email" in changes and changes["email"]:
        changes["email"] = str(changes["email"]).strip().lower()
        if db.query(Lead).filter(func.lower(Lead.email) == changes["email"], Lead.id != lead.id).first():
            raise HTTPException(status_code=409, detail="A lead with this email already exists")
    if "mobile_number" in changes:
        match = duplicate_mobile(db, changes["mobile_number"], lead.id)
        if match and not payload.allow_duplicate_mobile:
            raise HTTPException(status_code=409, detail={"code": "DUPLICATE_MOBILE", "message": "A lead with this mobile number already exists", "lead_id": match.lead_code})
    field_map = {"mobile_number": "phone", "lead_source": "source"}
    before = {}
    for field, value in changes.items():
        model_field = field_map.get(field, field)
        previous = getattr(lead, model_field)
        if previous != value:
            before[field] = {"from": previous, "to": value}
            setattr(lead, model_field, value)
    if before:
        if "status" in before:
            transition = before["status"]
            db.add(LeadActivity(lead_id=lead.id, actor_id=executive.id, activity_type="Status Change", description=f"Status changed from {transition['from']} to {transition['to']}"))
        else:
            db.add(LeadActivity(lead_id=lead.id, actor_id=executive.id, activity_type="Lead Updated", description="Lead details updated"))
        audit(db, lead, executive, "updated", before)
    if requested_status == "Won":
        convert_won_lead(db, lead, executive)
    db.commit(); db.refresh(lead)
    return serialize(lead)


@router.delete("/{lead_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_lead(lead_id: int, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    lead = owned_lead(db, lead_id, executive)
    converted_client = db.query(Client).filter(Client.converted_from_lead_id == lead.id).first()
    if converted_client:
        removed_at = datetime.utcnow()
        lead.is_archived, lead.archived_at = True, removed_at
        converted_client.is_archived, converted_client.archived_at = True, removed_at
        audit(db, lead, executive, "deleted_with_converted_client", {"client_id": converted_client.id, "recoverable": True})
        db.commit()
        return
    attachments = db.query(LeadAttachment).filter(LeadAttachment.lead_id == lead.id).all()
    for attachment in attachments:
        if exists(STORAGE_NAMESPACE, attachment.stored_name):
            delete_file(STORAGE_NAMESPACE, attachment.stored_name)
    lead.brief_attachment_id = None
    db.flush()
    db.query(LeadAttachment).filter(LeadAttachment.lead_id == lead.id).delete()
    db.query(LeadFollowUp).filter(LeadFollowUp.lead_id == lead.id).delete()
    db.query(LeadActivity).filter(LeadActivity.lead_id == lead.id).delete()
    db.query(LeadAuditLog).filter(LeadAuditLog.lead_id == lead.id).delete()
    db.delete(lead); db.commit()


@router.post("/{lead_id}/archive", response_model=LeadResponse)
def archive_lead(lead_id: int, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    lead = owned_lead(db, lead_id, executive)
    lead.is_archived, lead.archived_at = True, datetime.utcnow()
    converted_client = db.query(Client).filter(Client.converted_from_lead_id == lead.id).first()
    if converted_client:
        converted_client.is_archived, converted_client.archived_at = True, lead.archived_at
    audit(db, lead, executive, "archived"); db.commit(); db.refresh(lead)
    return serialize(lead)


@router.post("/{lead_id}/restore", response_model=LeadResponse)
def restore_lead(lead_id: int, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    lead = owned_lead(db, lead_id, executive)
    lead.is_archived, lead.archived_at = False, None
    converted_client = db.query(Client).filter(Client.converted_from_lead_id == lead.id).first()
    if converted_client:
        converted_client.is_archived, converted_client.archived_at = False, None
    audit(db, lead, executive, "restored"); db.commit(); db.refresh(lead)
    return serialize(lead)


@router.post("/{lead_id}/convert")
def convert_lead(lead_id: int, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    lead = owned_lead(db, lead_id, executive)
    if lead.status != "Won":
        raise HTTPException(status_code=409, detail="Only Won leads can be converted")
    client = convert_won_lead(db, lead, executive)
    db.commit()
    return {"client_id": client.id, "message": "Lead converted successfully"}


@router.get("/{lead_id}/activities")
def list_activities(lead_id: int, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    owned_lead(db, lead_id, executive)
    rows = db.query(LeadActivity).filter(LeadActivity.lead_id == lead_id).order_by(LeadActivity.created_at.desc()).all()
    return [{"id": row.id, "type": row.activity_type, "description": row.description, "actor": row.actor.name, "created_at": row.created_at} for row in rows]


def brief_response(lead: Lead):
    try:
        values = LeadBriefPayload.model_validate_json(lead.brief_json).model_dump(mode="json") if lead.brief_json else None
    except ValueError:
        values = None
    attachment = lead.brief_attachment
    return {"brief": values, "file": ({"id":attachment.id, "name":attachment.original_name,
        "content_type":attachment.content_type, "size_bytes":attachment.size_bytes,
        "can_preview":attachment.content_type in {"application/pdf", "image/jpeg", "image/png", "image/webp"},
        "created_at":attachment.created_at} if attachment else None)}


def generated_brief_pdf(lead: Lead, payload: LeadBriefPayload) -> bytes:
    """Build a selectable, multi-page PDF from the validated structured Brief."""
    values = payload.model_dump(mode="json")
    fields = [
        ("Client objectives", values["client_objectives"]),
        ("Design requirements", values["design_requirements"]),
        ("Branding requirements", values["branding_requirements"]),
        ("Brand guidelines", values["brand_guidelines"]),
        ("Product / service information", values["product_information"]),
        ("Required delivery date", values["required_delivery_date"]),
        ("Budget", values["budget"]), ("Open sides", values["open_sides"]),
        ("Counters", values["counters"]), ("Meeting rooms", values["meeting_rooms"]),
        ("Display units", values["display_units"]),
        ("Reception desk required", "Yes" if values["reception_desk"] else "No"),
        ("Storage requirements", values["storage_requirements"]),
        ("TV / LED requirements", values["tv_led_requirements"]),
        ("Lighting requirements", values["lighting_requirements"]),
        ("Furniture requirements", values["furniture_requirements"]),
        ("Special structures", values["special_structures"]),
        ("Previous booth references", values["previous_booth_references"]),
    ]
    lines = [("bold", "GLOBESCTIVE EXHIBITION"), ("bold", "STRUCTURED SALES BRIEF"),
             ("normal", f"Lead: {lead.lead_code or lead.id}"),
             ("normal", f"Company: {lead.company_name}"),
             ("normal", f"Contact: {lead.contact_person or '-'}"), ("normal", "")]
    for label, value in fields:
        lines.append(("bold", label))
        paragraphs = str(value if value not in {None, ""} else "-").splitlines() or ["-"]
        for paragraph in paragraphs:
            lines.extend(("normal", part) for part in (textwrap.wrap(paragraph, width=82) or [""]))
        lines.append(("normal", ""))
    per_page = 45
    pages = [lines[index:index + per_page] for index in range(0, len(lines), per_page)]
    page_count = len(pages)
    normal_font_id, bold_font_id = 3 + page_count * 2, 4 + page_count * 2
    page_ids = list(range(3, 3 + page_count))
    content_ids = list(range(3 + page_count, 3 + page_count * 2))
    objects = ["<< /Type /Catalog /Pages 2 0 R >>",
               f"<< /Type /Pages /Kids [{' '.join(f'{item} 0 R' for item in page_ids)}] /Count {page_count} >>"]
    for content_id in content_ids:
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 {normal_font_id} 0 R /F2 {bold_font_id} 0 R >> >> /Contents {content_id} 0 R >>")
    for page_lines in pages:
        commands = ["BT", "48 790 Td", "14 TL"]
        for style, line in page_lines:
            safe = str(line).encode("latin-1", "replace").decode("latin-1").replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            commands.append(f"/{'F2' if style == 'bold' else 'F1'} 10 Tf ({safe}) Tj T*")
        commands.append("ET")
        content = " ".join(commands)
        objects.append(f"<< /Length {len(content.encode('latin-1'))} >>\nstream\n{content}\nendstream")
    objects.extend(("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
                    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>"))
    output = bytearray(b"%PDF-1.4\n"); offsets = []
    for index, item in enumerate(objects, 1):
        offsets.append(len(output)); output.extend(f"{index} 0 obj\n".encode()); output.extend(item.encode("latin-1")); output.extend(b"\nendobj\n")
    xref = len(output); output.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets: output.extend(f"{offset:010d} 00000 n \n".encode())
    output.extend(f"trailer << /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode())
    return bytes(output)


@router.get("/{lead_id}/brief")
def get_brief(lead_id: int, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    return brief_response(owned_lead(db, lead_id, executive))


@router.put("/{lead_id}/brief")
def save_lead_brief(lead_id: int, brief: str = Form(...),
                    executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    lead = owned_lead(db, lead_id, executive)
    if lead.status not in {"Meeting Scheduled", "Brief"}:
        raise HTTPException(status_code=409, detail="Complete the Meeting step before filling the Brief")
    try:
        payload = LeadBriefPayload.model_validate_json(brief)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Complete all required Brief fields") from exc
    content = generated_brief_pdf(lead, payload)
    stored_name = f"{lead.id}-brief-{uuid.uuid4().hex}.pdf"
    original_name = f"{lead.lead_code or f'LEAD-{lead.id:06d}'}-Brief.pdf"
    write_bytes(STORAGE_NAMESPACE, stored_name, content, "application/pdf")
    previous_stored_name = None
    file_row = lead.brief_attachment
    if file_row:
        previous_stored_name = file_row.stored_name
        file_row.original_name = original_name
        file_row.stored_name = stored_name
        file_row.content_type = "application/pdf"
        file_row.size_bytes = len(content)
        file_row.category = "Brief"
    else:
        file_row = LeadAttachment(lead_id=lead.id, uploaded_by=executive.id,
            original_name=original_name, stored_name=stored_name,
            content_type="application/pdf", size_bytes=len(content), category="Brief")
        db.add(file_row); db.flush(); lead.brief_attachment_id = file_row.id
        register_external_document(db, source_kind="lead_attachment", source_id=file_row.id,
            source_path=ATTACHMENTS_DIRECTORY / stored_name, original_name=file_row.original_name,
            content_type=file_row.content_type, size_bytes=file_row.size_bytes, uploaded_by=executive.id,
            related_module="Lead", related_record_id=lead.id, document_type="Agreement")
    lead.brief_json = json.dumps(payload.model_dump(mode="json"))
    lead.status = "Brief"
    db.add(LeadActivity(lead_id=lead.id, actor_id=executive.id, activity_type="Brief",
        description=f"Structured Brief completed; generated file: {original_name}"))
    audit(db, lead, executive, "brief_completed", {"brief_attachment_id":lead.brief_attachment_id})
    db.commit(); db.refresh(lead)
    if previous_stored_name and previous_stored_name != stored_name:
        try:
            delete_file(STORAGE_NAMESPACE, previous_stored_name)
        except HTTPException:
            # The newly generated PDF is already committed and usable. A stale
            # superseded object must not make the successful Brief save fail.
            pass
    return brief_response(lead)


@router.get("/{lead_id}/brief/file")
def lead_brief_file(lead_id: int, download: bool = False,
                    executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    lead = owned_lead(db, lead_id, executive)
    row = lead.brief_attachment
    if not row or not exists(STORAGE_NAMESPACE, row.stored_name):
        raise HTTPException(status_code=404, detail="Brief file not found")
    return file_response(STORAGE_NAMESPACE, row.stored_name, row.content_type, row.original_name, inline=not download)


@router.get("/{lead_id}/attachments")
def list_attachments(lead_id: int, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    owned_lead(db, lead_id, executive)
    rows = db.query(LeadAttachment).filter(LeadAttachment.lead_id == lead_id).order_by(LeadAttachment.created_at.desc()).all()
    return [{"id": row.id, "name": row.original_name, "content_type": row.content_type, "size_bytes": row.size_bytes, "category": row.category, "created_at": row.created_at} for row in rows]


@router.post("/{lead_id}/attachments", status_code=status.HTTP_201_CREATED)
async def upload_attachment(lead_id: int, attachment: UploadFile = File(...), category: str = Form("Lead Document"), executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    lead = owned_lead(db, lead_id, executive)
    if attachment.content_type not in ALLOWED_ATTACHMENTS:
        raise HTTPException(status_code=415, detail="Use PDF, JPG, PNG, WebP, DOCX, or XLSX attachments")
    content = await attachment.read()
    if not content or len(content) > 10 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Attachment must be between 1 byte and 10 MB")
    suffix = Path(attachment.filename or "attachment").suffix.lower()
    stored_name = f"{lead.id}-{uuid.uuid4().hex}{suffix}"
    write_bytes(STORAGE_NAMESPACE, stored_name, content, attachment.content_type)
    allowed_categories = {"Lead Document", "Meeting Notes"}
    row = LeadAttachment(lead_id=lead.id, uploaded_by=executive.id, original_name=Path(attachment.filename or "attachment").name, stored_name=stored_name, content_type=attachment.content_type, size_bytes=len(content), category=category if category in allowed_categories else "Lead Document")
    db.add(row); db.flush()
    register_external_document(db, source_kind="lead_attachment", source_id=row.id,
        source_path=ATTACHMENTS_DIRECTORY / stored_name, original_name=row.original_name,
        content_type=row.content_type, size_bytes=row.size_bytes, uploaded_by=executive.id,
        related_module="Lead", related_record_id=lead.id, document_type="Agreement")
    audit(db, lead, executive, "attachment_uploaded", {"attachment_id": row.id, "name": row.original_name}); db.commit(); db.refresh(row)
    return {"id": row.id, "name": row.original_name, "size_bytes": row.size_bytes, "created_at": row.created_at}


@router.get("/{lead_id}/attachments/{attachment_id}/download")
def download_attachment(lead_id: int, attachment_id: int, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    owned_lead(db, lead_id, executive)
    row = db.query(LeadAttachment).filter(LeadAttachment.id == attachment_id, LeadAttachment.lead_id == lead_id).first()
    if not row or not exists(STORAGE_NAMESPACE, row.stored_name):
        raise HTTPException(status_code=404, detail="Attachment not found")
    return file_response(STORAGE_NAMESPACE, row.stored_name, row.content_type, row.original_name)


@router.post("/{lead_id}/activities", status_code=status.HTTP_201_CREATED)
def add_activity(lead_id: int, payload: ActivityCreate, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    lead = owned_lead(db, lead_id, executive)
    row = LeadActivity(lead_id=lead.id, actor_id=executive.id, activity_type=payload.activity_type, description=payload.description)
    db.add(row); audit(db, lead, executive, "activity_recorded", {"type": payload.activity_type}); db.commit(); db.refresh(row)
    return {"id": row.id, "type": row.activity_type, "description": row.description, "created_at": row.created_at}


@router.post("/{lead_id}/followups", status_code=status.HTTP_201_CREATED)
def add_followup(lead_id: int, payload: FollowUpCreate, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    lead = owned_lead(db, lead_id, executive)
    row = LeadFollowUp(lead_id=lead.id, executive_id=executive.id, due_at=payload.due_at, notes=payload.notes)
    lead.follow_up_date = payload.due_at
    db.add(row); db.add(LeadActivity(lead_id=lead.id, actor_id=executive.id, activity_type="Follow-up", description=f"Follow-up scheduled for {payload.due_at}"))
    audit(db, lead, executive, "followup_scheduled", {"due_at": payload.due_at}); db.commit(); db.refresh(row)
    return {"id": row.id, "due_at": row.due_at, "notes": row.notes, "is_completed": row.is_completed}


@router.patch("/{lead_id}/followups/{followup_id}")
def complete_followup(lead_id: int, followup_id: int, payload: FollowUpComplete, executive: User = Depends(require_role(["Sales Executive"])), db: Session = Depends(get_db)):
    lead = owned_lead(db, lead_id, executive)
    row = db.query(LeadFollowUp).filter(LeadFollowUp.id == followup_id, LeadFollowUp.lead_id == lead.id, LeadFollowUp.executive_id == executive.id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Follow-up not found")
    row.is_completed, row.completed_at, row.outcome = True, datetime.utcnow(), payload.outcome
    db.add(LeadActivity(lead_id=lead.id, actor_id=executive.id, activity_type="Follow-up Completed", description=payload.outcome))
    audit(db, lead, executive, "followup_completed", {"followup_id": row.id, "outcome": payload.outcome}); db.commit()
    return {"message": "Follow-up completed"}
