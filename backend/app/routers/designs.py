import json
from datetime import date, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.database import get_db
from app.dependencies import get_current_user
from app.models import (
    BusinessDocument, Client, DesignFeedback, DesignRequest,
    DesignStageHistory, DesignTask, DesignVersion, DocumentAuditLog,
    DocumentVersion, ProductionHandover, User,
)
router = APIRouter(prefix="/api/designs", tags=["Design Team"])
STAGES = ["New Request", "Brief Received", "Assigned", "Concept Design", "Internal Review", "Client Review", "Revision", "Client Approval", "Production Drawing", "Production"]
FILE_TYPES = ["3D Render", "2D Layout", "Floor Plan", "Elevation", "Electrical Drawing", "Production Drawing", "Material Specification", "Artwork", "PDF", "Client Reference Image"]
EXTENSIONS = {".pdf", ".docx", ".xlsx", ".jpg", ".jpeg", ".png", ".zip"}
MIME_TYPES = {".pdf":"application/pdf", ".docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".jpg":"image/jpeg", ".jpeg":"image/jpeg", ".png":"image/png", ".zip":"application/zip"}
STORAGE = Path(__file__).resolve().parents[2] / "document_storage"
MAX_BYTES = 20 * 1024 * 1024


class BriefPayload(BaseModel):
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


class AssignPayload(BaseModel):
    designer_id: int
    deadline: datetime | None = None


class FeedbackPayload(BaseModel):
    feedback: str = Field(min_length=2)


class TaskPayload(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    description: str | None = None
    assigned_to: int
    deadline: datetime


class TaskStatusPayload(BaseModel):
    status: Literal["Pending", "In Progress", "Completed"]


class HandoverPayload(BaseModel):
    material_specifications: str = Field(min_length=1)
    branding_artwork: str | None = None
    electrical_requirements: str | None = None
    furniture_requirements: str | None = None
    fabrication_requirements: str | None = None
    installation_requirements: str | None = None


def role_name(user):
    return user.role.name


def scoped_query(db: Session, user: User):
    query = db.query(DesignRequest)
    if role_name(user) in {"Administrator", "Sales Manager", "Managing Director"}:
        return query
    if role_name(user) == "Design Team":
        return query.filter(or_(DesignRequest.assigned_designer_id == user.id, DesignRequest.assigned_designer_id.is_(None)))
    if role_name(user) == "Sales Executive":
        return query.filter(DesignRequest.sales_executive_id == user.id)
    return query.filter(False)


def get_request(db, request_id, user):
    row = scoped_query(db, user).filter(DesignRequest.id == request_id).first()
    if not row:
        raise HTTPException(404, "Design request not found")
    return row


def ensure_modify(row, user):
    if role_name(user) in {"Administrator", "Sales Manager"}:
        return
    if role_name(user) == "Design Team" and (row.assigned_designer_id in {None, user.id}):
        return
    if role_name(user) == "Sales Executive" and row.sales_executive_id == user.id and row.current_stage in {"New Request", "Brief Received"}:
        return
    raise HTTPException(403, "You cannot modify this design request")


def add_stage(db, row, stage, user, status_value="Completed", notes=None, deadline=None):
    row.current_stage = stage
    row.status = stage
    db.add(DesignStageHistory(design_request_id=row.id, stage=stage, status=status_value,
        responsible_user_id=user.id, deadline=deadline, notes=notes,
        completed_at=datetime.utcnow() if status_value == "Completed" else None))


def notify(db, recipient_id, row, title, message, key):
    from app.routers.notifications import create_notification
    create_notification(db, recipient_id, "System Alert", title, message, "Design Request", row.id, "/designs", key)


def serialize_version(db, version):
    current = db.query(DocumentVersion).filter_by(document_id=version.document_id, version_number=version.document.current_version).first()
    return {"id":version.id, "version":version.version_number, "label":version.label, "status":version.status,
        "is_final":version.is_final, "is_locked":version.is_locked, "document_id":version.document_id,
        "filename":current.original_name if current else None, "content_type":current.content_type if current else None,
        "can_preview":bool(current and current.extension in {".pdf", ".jpg", ".jpeg", ".png"}),
        "uploaded_by":version.uploader.name, "created_at":version.created_at}


def serialize(db, row, detail=False):
    booth, exhibition = row.booth, row.exhibition
    result = {"id":row.id, "request_id":row.request_code, "status":row.status, "current_stage":row.current_stage,
        "client_id":row.client_id, "company_name":row.client.company_name, "exhibition_id":row.exhibition_id,
        "exhibition_name":exhibition.name, "exhibition_start":exhibition.start_date, "exhibition_end":exhibition.end_date,
        "venue":exhibition.venue, "hall_number":booth.hall_number, "booth_id":row.booth_id,
        "booth_code":booth.booth_code, "booth_number":booth.booth_number, "width":float(booth.width), "length":float(booth.length),
        "area":float(booth.area), "booth_type":booth.category.name, "booking_id":row.booking_id,
        "sales_executive":row.sales_executive.name, "assigned_designer_id":row.assigned_designer_id,
        "assigned_designer":row.assigned_designer.name if row.assigned_designer else "Unassigned",
        "required_delivery_date":row.required_delivery_date, "budget":float(row.budget) if row.budget is not None else None,
        "created_at":row.created_at, "updated_at":row.updated_at}
    if detail:
        result["brief"] = {key:getattr(row,key) for key in BriefPayload.model_fields}
        result["stages"] = [{"id":x.id,"stage":x.stage,"status":x.status,"responsible":x.responsible_user.name if x.responsible_user else "System","deadline":x.deadline,"notes":x.notes,"completed_at":x.completed_at,"created_at":x.created_at} for x in db.query(DesignStageHistory).filter_by(design_request_id=row.id).order_by(DesignStageHistory.id).all()]
        result["versions"] = [serialize_version(db,x) for x in db.query(DesignVersion).filter_by(design_request_id=row.id).order_by(DesignVersion.version_number.desc()).all()]
        result["feedback"] = [{"id":x.id,"version_id":x.design_version_id,"feedback":x.feedback,"type":x.feedback_type,"created_by":x.creator.name,"created_at":x.created_at} for x in db.query(DesignFeedback).filter_by(design_request_id=row.id).order_by(DesignFeedback.created_at.desc()).all()]
        result["tasks"] = [{"id":x.id,"task_id":x.task_code,"title":x.title,"description":x.description,"assigned_to":x.assigned_to,"assignee":x.assignee.name,"deadline":x.deadline,"status":x.status,"completed_at":x.completed_at} for x in db.query(DesignTask).filter_by(design_request_id=row.id).order_by(DesignTask.deadline).all()]
        handover = db.query(ProductionHandover).filter_by(design_request_id=row.id).first()
        result["handover"] = {"handover_id":handover.handover_code,"approved_dimensions":handover.approved_dimensions,"handed_over_at":handover.handed_over_at} if handover else None
    return result


@router.get("/options")
def options(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if role_name(user) not in {"Administrator","Sales Manager","Sales Executive","Design Team","Managing Director"}: raise HTTPException(403,"Design module access denied")
    designers = db.query(User).filter(User.is_active.is_(True), User.role.has(name="Design Team")).order_by(User.name).all()
    return {"stages":STAGES,"file_types":FILE_TYPES,"designers":[{"id":x.id,"name":x.name,"email":x.email} for x in designers]}


@router.get("/dashboard")
def dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    query = scoped_query(db,user); rows=query.all(); today=date.today()
    completed=[x for x in rows if x.approved_at]
    turnaround=[(x.approved_at-x.created_at).total_seconds()/86400 for x in completed]
    workload=db.query(User.name,func.count(DesignRequest.id)).join(DesignRequest,DesignRequest.assigned_designer_id==User.id).filter(User.role.has(name="Design Team"),DesignRequest.status!="Production").group_by(User.id).all()
    return {"total":len(rows),"new":sum(x.status=="New Request" for x in rows),"in_progress":sum(x.status in {"Brief Received","Assigned","Concept Design","Internal Review","Production Drawing"} for x in rows),"awaiting_client_approval":sum(x.status=="Client Review" for x in rows),"revisions":sum(x.status=="Revision" for x in rows),"approved":len(completed),"overdue":sum(bool(x.required_delivery_date and x.required_delivery_date<today and not x.approved_at) for x in rows),"due_today":sum(x.required_delivery_date==today and not x.approved_at for x in rows),"designer_workload":[{"designer":name,"open_requests":count} for name,count in workload],"average_turnaround_days":round(sum(turnaround)/len(turnaround),1) if turnaround else None}


@router.get("")
def list_requests(status_filter:str|None=None, search:str|None=None, user:User=Depends(get_current_user), db:Session=Depends(get_db)):
    query=scoped_query(db,user)
    if status_filter: query=query.filter(DesignRequest.status==status_filter)
    if search:
        term=f"%{search.strip()}%";query=query.join(Client).filter(or_(DesignRequest.request_code.ilike(term),Client.company_name.ilike(term)))
    return [serialize(db,x) for x in query.order_by(DesignRequest.updated_at.desc()).all()]


@router.get("/{request_id}")
def detail(request_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)): return serialize(db,get_request(db,request_id,user),True)


@router.put("/{request_id}/brief")
def save_brief(request_id:int,payload:BriefPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);ensure_modify(row,user)
    if row.approved_at: raise HTTPException(409,"Approved design requests are locked")
    if payload.required_delivery_date>row.exhibition.start_date: raise HTTPException(422,"Design delivery must be on or before the exhibition start date")
    for key,value in payload.model_dump().items(): setattr(row,key,value)
    if STAGES.index(row.current_stage)<STAGES.index("Brief Received"): add_stage(db,row,"Brief Received",user,notes="Structured design brief completed")
    record_audit(db,module="Design",action="Design brief updated",user=user,new_value={"request":row.request_code})
    db.commit();return serialize(db,row,True)


@router.post("/{request_id}/assign")
def assign(request_id:int,payload:AssignPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);ensure_modify(row,user)
    if STAGES.index(row.current_stage) < STAGES.index("Brief Received"): raise HTTPException(409,"Complete the structured design brief before assignment")
    designer=db.query(User).filter_by(id=payload.designer_id,is_active=True).first()
    if not designer or designer.role.name!="Design Team": raise HTTPException(422,"Select an active Design Team user")
    if role_name(user)=="Design Team" and designer.id!=user.id: raise HTTPException(403,"Design Team users can only assign a request to themselves")
    row.assigned_designer_id=designer.id;add_stage(db,row,"Assigned",designer,notes=f"Assigned by {user.name}",deadline=payload.deadline)
    notify(db,designer.id,row,f"Design request assigned: {row.client.company_name}",f"You were assigned {row.request_code} for booth {row.booth.booth_number}.",f"design-assigned:{row.id}:{designer.id}")
    db.commit();return serialize(db,row,True)


async def store(upload):
    original=Path(upload.filename or "design-file").name;extension=Path(original).suffix.lower()
    if extension not in EXTENSIONS: raise HTTPException(422,"Allowed formats: PDF, DOCX, XLSX, JPG, PNG and ZIP")
    content=await upload.read(MAX_BYTES+1)
    if not content: raise HTTPException(422,"The uploaded file is empty")
    if len(content)>MAX_BYTES: raise HTTPException(413,"Design files cannot exceed 20 MB")
    valid = (extension==".pdf" and content.startswith(b"%PDF-")) or (extension in {".docx",".xlsx",".zip"} and content.startswith(b"PK")) or (extension in {".jpg",".jpeg"} and content.startswith(b"\xff\xd8\xff")) or (extension==".png" and content.startswith(b"\x89PNG\r\n\x1a\n"))
    if not valid: raise HTTPException(422,"File content does not match its extension")
    stored=f"{uuid4().hex}{extension}";(STORAGE/stored).write_bytes(content)
    return original,stored,MIME_TYPES[extension],extension,len(content)


@router.post("/{request_id}/versions",status_code=status.HTTP_201_CREATED)
async def upload_version(request_id:int,label:str=Form(...),file_type:str=Form(...),attachment:UploadFile=File(...),user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);ensure_modify(row,user)
    if row.approved_at: raise HTTPException(409,"The final approved design is locked")
    if row.assigned_designer_id!=user.id and role_name(user)!="Administrator": raise HTTPException(403,"Only the assigned designer can upload design versions")
    if row.current_stage not in {"Assigned","Revision"}: raise HTTPException(409,"A version can be uploaded after assignment or when a revision is requested")
    if file_type not in FILE_TYPES: raise HTTPException(422,"Invalid design file type")
    original,stored,content_type,extension,size=await store(attachment)
    number=(db.query(func.max(DesignVersion.version_number)).filter_by(design_request_id=row.id).scalar() or 0)+1
    document=BusinessDocument(name=f"{row.request_code} · {file_type}",document_type="Booth Design",description=label,tags=f"design,{file_type}",related_module="Design Request",related_record_id=row.id,client_id=row.client_id,current_version=1,uploaded_by=user.id)
    db.add(document);db.flush();document.document_code=f"DOC-{document.id:06d}"
    db.add(DocumentVersion(document_id=document.id,version_number=1,original_name=original,stored_name=stored,content_type=content_type,extension=extension,size_bytes=size,uploaded_by=user.id))
    db.add(DocumentAuditLog(document_id=document.id,actor_id=user.id,action="uploaded_for_design",details=json.dumps({"design_request":row.request_code,"file_type":file_type})))
    version=DesignVersion(design_request_id=row.id,version_number=number,label=label,document_id=document.id,status="Draft",uploaded_by=user.id);db.add(version)
    add_stage(db,row,"Concept Design" if number==1 else "Revision",user,notes=f"Version {number} uploaded: {label}")
    db.commit();return serialize(db,row,True)


@router.get("/versions/{version_id}/file")
def version_file(version_id:int,download:bool=False,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    version=db.query(DesignVersion).filter_by(id=version_id).first()
    if not version: raise HTTPException(404,"Design version not found")
    get_request(db,version.design_request_id,user)
    file=db.query(DocumentVersion).filter_by(document_id=version.document_id,version_number=version.document.current_version).first();path=STORAGE/(file.stored_name if file else "")
    if not file or not path.is_file(): raise HTTPException(404,"Design file not found")
    return FileResponse(path,media_type=file.content_type,filename=file.original_name if download else None,content_disposition_type="attachment" if download else "inline")


@router.post("/{request_id}/internal-review")
def internal_review(request_id:int,payload:FeedbackPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);ensure_modify(row,user)
    if row.assigned_designer_id!=user.id and role_name(user)!="Administrator": raise HTTPException(403,"Only the assigned designer can complete internal review")
    if row.current_stage not in {"Concept Design","Revision"}: raise HTTPException(409,"Internal review follows a newly uploaded concept or revision")
    version=db.query(DesignVersion).filter_by(design_request_id=row.id).order_by(DesignVersion.version_number.desc()).first()
    if not version: raise HTTPException(409,"Upload a concept before internal review")
    version.status="Internally Reviewed";add_stage(db,row,"Internal Review",user,notes=payload.feedback)
    db.commit();return serialize(db,row,True)


@router.post("/{request_id}/send-client")
def send_client(request_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);ensure_modify(row,user)
    if row.assigned_designer_id!=user.id and role_name(user)!="Administrator": raise HTTPException(403,"Only the assigned designer can submit a design for client review")
    if row.current_stage!="Internal Review": raise HTTPException(409,"Complete internal review before client review")
    version=db.query(DesignVersion).filter_by(design_request_id=row.id).order_by(DesignVersion.version_number.desc()).first()
    if not version or version.status!="Internally Reviewed": raise HTTPException(409,"Complete internal review before sending the design to the client")
    version.status="Client Reviewing";add_stage(db,row,"Client Review",user,notes=f"Version {version.version_number} sent for client review")
    notify(db,row.sales_executive_id,row,f"Client review required: {row.client.company_name}",f"Design V{version.version_number} is ready for client review.",f"design-client-review:{version.id}")
    db.commit();return serialize(db,row,True)


@router.post("/{request_id}/feedback")
def feedback(request_id:int,payload:FeedbackPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user)
    if role_name(user) not in {"Administrator","Sales Manager","Sales Executive"}: raise HTTPException(403,"Client feedback must be recorded by Sales or Management")
    version=db.query(DesignVersion).filter_by(design_request_id=row.id).order_by(DesignVersion.version_number.desc()).first()
    if not version or version.status!="Client Reviewing": raise HTTPException(409,"Only a design under client review can receive client feedback")
    db.add(DesignFeedback(design_request_id=row.id,design_version_id=version.id,feedback=payload.feedback,created_by=user.id))
    version.status="Changes Requested";add_stage(db,row,"Revision",user,notes=payload.feedback)
    notify(db,row.assigned_designer_id,row,f"Revision required: {row.client.company_name}",payload.feedback,f"design-feedback:{version.id}:{row.id}")
    db.commit();return serialize(db,row,True)


@router.post("/{request_id}/approve")
def approve(request_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user)
    if role_name(user) not in {"Administrator","Sales Manager","Sales Executive"}: raise HTTPException(403,"Client approval must be recorded by Sales or Management")
    version=db.query(DesignVersion).filter_by(design_request_id=row.id).order_by(DesignVersion.version_number.desc()).first()
    if not version or version.status!="Client Reviewing": raise HTTPException(409,"Only a design under client review can be approved")
    for old in db.query(DesignVersion).filter_by(design_request_id=row.id).all(): old.is_final=False
    version.status="Approved";version.is_final=True;version.is_locked=True;row.final_version_id=version.id;row.approved_at=datetime.utcnow()
    add_stage(db,row,"Client Approval",user,notes=f"Version {version.version_number} locked as FINAL")
    notify(db,row.assigned_designer_id,row,f"Design approved: {row.client.company_name}",f"Version {version.version_number} is locked as FINAL and ready for production drawings.",f"design-approved:{version.id}")
    db.commit();return serialize(db,row,True)


@router.post("/{request_id}/tasks",status_code=status.HTTP_201_CREATED)
def create_task(request_id:int,payload:TaskPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);ensure_modify(row,user)
    assignee=db.query(User).filter_by(id=payload.assigned_to,is_active=True).first()
    if not assignee or assignee.role.name!="Design Team": raise HTTPException(422,"Design tasks can only be assigned to active Design Team users")
    task=DesignTask(design_request_id=row.id,title=payload.title,description=payload.description,assigned_to=assignee.id,deadline=payload.deadline,status="Pending",created_by=user.id);db.add(task);db.flush();task.task_code=f"DTASK-{task.id:06d}"
    notify(db,assignee.id,row,f"Design task assigned: {payload.title}",f"{row.client.company_name} · due {payload.deadline.strftime('%d %b %Y %I:%M %p')}.",f"design-task:{task.id}")
    db.commit();return serialize(db,row,True)


@router.put("/{request_id}/tasks/{task_id}")
def task_status(request_id:int,task_id:int,payload:TaskStatusPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);task=db.query(DesignTask).filter_by(id=task_id,design_request_id=row.id).first()
    if not task: raise HTTPException(404,"Design task not found")
    if task.assigned_to!=user.id and role_name(user) not in {"Administrator","Sales Manager"}: raise HTTPException(403,"Only the assignee can update this task")
    task.status=payload.status;task.completed_at=datetime.utcnow() if payload.status=="Completed" else None;db.commit();return serialize(db,row,True)


@router.post("/{request_id}/handover")
def handover(request_id:int,payload:HandoverPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_request(db,request_id,user);ensure_modify(row,user)
    if row.assigned_designer_id!=user.id and role_name(user)!="Administrator": raise HTTPException(403,"Only the assigned designer can hand the approved design to production")
    if not row.approved_at or not row.final_version_id: raise HTTPException(409,"Client approval is required before production handover")
    if db.query(ProductionHandover).filter_by(design_request_id=row.id).first(): raise HTTPException(409,"This design has already been handed over")
    version=db.query(DesignVersion).filter_by(id=row.final_version_id,is_final=True,is_locked=True).first()
    if not version: raise HTTPException(409,"The final approved version is missing or unlocked")
    add_stage(db,row,"Production Drawing",user,notes="Approved design prepared for production")
    hand=ProductionHandover(design_request_id=row.id,final_version_id=version.id,approved_dimensions=f"{row.booth.width} × {row.booth.length} m",handed_over_by=user.id,**payload.model_dump());db.add(hand);db.flush();hand.handover_code=f"HANDOVER-{hand.id:06d}"
    row.material_specifications=payload.material_specifications;row.electrical_requirements=payload.electrical_requirements;row.furniture_requirements=payload.furniture_requirements;row.fabrication_requirements=payload.fabrication_requirements;row.installation_requirements=payload.installation_requirements;add_stage(db,row,"Production",user,notes=f"Production handover {hand.handover_code} completed");row.completed_at=datetime.utcnow()
    record_audit(db,module="Design",action="Production handover completed",user=user,new_value={"request":row.request_code,"handover":hand.handover_code})
    db.commit();return serialize(db,row,True)
