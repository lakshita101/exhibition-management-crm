import json, os, smtplib
from datetime import datetime, timedelta
from email.message import EmailMessage
from io import BytesIO
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user, require_role
from app.models import Client, Exhibition, Lead, SalesTask, TaskAuditLog, User

router=APIRouter(prefix="/api/tasks",tags=["Task & Calendar Management"])
TYPES=["Call","Meeting","Email","Site Visit","Reminder","Internal Discussion"]
PRIORITIES=["Low","Medium","High","Critical"]
STATUSES=["Pending","Completed"]

class TaskPayload(BaseModel):
    title:str=Field(min_length=1,max_length=180)
    description:str|None=None
    task_type:Literal["Call","Meeting","Email","Site Visit","Reminder","Internal Discussion"]
    priority:Literal["Low","Medium","High","Critical"]="Medium"
    assigned_to:int|None=None
    start_at:datetime
    due_at:datetime
    reminder_at:datetime|None=None
    lead_id:int|None=None
    client_id:int|None=None
    exhibition_id:int|None=None
    @model_validator(mode="after")
    def dates(self):
        if self.due_at<self.start_at: raise ValueError("Due date must be after the start date")
        if self.reminder_at and self.reminder_at>self.due_at: raise ValueError("Reminder must be on or before the due date")
        return self

class ReschedulePayload(BaseModel):
    start_at:datetime;due_at:datetime;reminder_at:datetime|None=None
    @model_validator(mode="after")
    def dates(self):
        if self.due_at<self.start_at: raise ValueError("Due date must be after the start date")
        return self

def query_for(db,user):
    q=db.query(SalesTask)
    if user.role.name in {"Administrator"}: return q
    if user.role.name=="Sales Manager": return q.join(User,SalesTask.assigned_to==User.id).filter(or_(SalesTask.assigned_to==user.id,User.role.has(name="Sales Executive")))
    return q.filter(SalesTask.assigned_to==user.id)

def get_task(db,task_id,user):
    row=query_for(db,user).filter(SalesTask.id==task_id).first()
    if not row: raise HTTPException(status_code=404,detail="Task not found")
    return row

def audit(db,row,user,action,details=None): db.add(TaskAuditLog(task_id=row.id,actor_id=user.id,action=action,details=json.dumps(details,default=str) if details else None))

def serialize(db,row,detail=False):
    assignee=db.query(User).filter_by(id=row.assigned_to).first();creator=db.query(User).filter_by(id=row.created_by).first() if row.created_by else None
    start_at=row.start_at or row.due_at
    result={"id":row.id,"task_id":row.task_code,"title":row.title,"description":row.description,"task_type":row.task_type,"priority":row.priority,"status":row.status,"assigned_to":row.assigned_to,"assignee":assignee.name if assignee else "Unassigned","start_at":start_at,"due_at":row.due_at,"reminder_at":row.reminder_at,"reminder_sent_at":row.reminder_sent_at,"completed_at":row.completed_at,"lead_id":row.lead_id,"client_id":row.client_id,"exhibition_id":row.exhibition_id,"created_by":creator.name if creator else None,"is_overdue":row.status!="Completed" and row.due_at<datetime.utcnow()}
    if detail: result["audit"]=[{"action":x.action,"details":json.loads(x.details) if x.details else None,"actor":x.actor.name,"created_at":x.created_at} for x in db.query(TaskAuditLog).filter_by(task_id=row.id).order_by(TaskAuditLog.created_at.desc()).all()]
    return result

def assignment(payload,user,db):
    target=payload.assigned_to or user.id
    if user.role.name not in {"Sales Manager","Administrator"} and target!=user.id: raise HTTPException(status_code=403,detail="You can only assign tasks to yourself")
    assignee=db.query(User).filter_by(id=target,is_active=True).first()
    if not assignee: raise HTTPException(status_code=404,detail="Assignee not found")
    if user.role.name=="Sales Manager" and assignee.id!=user.id and assignee.role.name!="Sales Executive": raise HTTPException(status_code=403,detail="Sales Managers can only assign tasks to Sales Executives")
    return target

@router.get("/options")
def options(user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    employees=db.query(User).filter_by(is_active=True)
    if user.role.name=="Sales Manager": employees=employees.filter(or_(User.id==user.id,User.role.has(name="Sales Executive")))
    elif user.role.name!="Administrator": employees=employees.filter(User.id==user.id)
    return {"types":TYPES,"priorities":PRIORITIES,"statuses":STATUSES,"employees":[{"id":x.id,"name":x.name,"role":x.role.name} for x in employees.order_by(User.name).all()],"leads":[{"id":x.id,"name":x.company_name} for x in db.query(Lead).filter_by(is_archived=False).all()],"clients":[{"id":x.id,"name":x.company_name} for x in db.query(Client).filter_by(is_archived=False).all()],"exhibitions":[{"id":x.id,"name":x.name} for x in db.query(Exhibition).filter_by(is_archived=False).all()]}

@router.get("")
def list_tasks(priority:str|None=None,task_type:str|None=None,status_filter:str|None=None,date_from:datetime|None=None,date_to:datetime|None=None,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    q=query_for(db,user)
    if priority:q=q.filter(SalesTask.priority==priority)
    if task_type:q=q.filter(SalesTask.task_type==task_type)
    if status_filter:q=q.filter(SalesTask.status==status_filter)
    if date_from:q=q.filter(SalesTask.due_at>=date_from)
    if date_to:q=q.filter(SalesTask.start_at<=date_to)
    return [serialize(db,x) for x in q.order_by(SalesTask.start_at,SalesTask.due_at).all()]

@router.post("",status_code=status.HTTP_201_CREATED)
def create(payload:TaskPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    target=assignment(payload,user,db);row=SalesTask(title=payload.title,description=payload.description,task_type=payload.task_type,priority=payload.priority,status="Pending",assigned_to=target,created_by=user.id,start_at=payload.start_at,due_at=payload.due_at,reminder_at=payload.reminder_at,lead_id=payload.lead_id,client_id=payload.client_id,exhibition_id=payload.exhibition_id,updated_at=datetime.utcnow());db.add(row);db.flush();row.task_code=f"TASK-{row.id:06d}";audit(db,row,user,"created",payload.model_dump());db.commit();db.refresh(row);return serialize(db,row,True)

@router.get("/calendar.ics")
def calendar_export(user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    lines=["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Globesctive//Task Calendar//EN"]
    for row in query_for(db,user).filter(SalesTask.status!="Completed").all():
        start=row.start_at or row.due_at;lines += ["BEGIN:VEVENT",f"UID:{row.task_code}@globesctive",f"DTSTART:{start.strftime('%Y%m%dT%H%M%SZ')}",f"DTEND:{row.due_at.strftime('%Y%m%dT%H%M%SZ')}",f"SUMMARY:{row.title.replace(chr(10),' ')}",f"DESCRIPTION:{(row.description or '').replace(chr(10),' ')}","END:VEVENT"]
    lines.append("END:VCALENDAR");data="\r\n".join(lines).encode();return StreamingResponse(BytesIO(data),media_type="text/calendar",headers={"Content-Disposition":'attachment; filename="globesctive-tasks.ics"'})

@router.get("/{task_id}")
def detail(task_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)): return serialize(db,get_task(db,task_id,user),True)

@router.put("/{task_id}")
def update(task_id:int,payload:TaskPayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_task(db,task_id,user);target=assignment(payload,user,db);before=serialize(db,row)
    for key,value in payload.model_dump().items(): setattr(row,key,value)
    row.assigned_to=target;row.reminder_sent_at=None;row.updated_at=datetime.utcnow();audit(db,row,user,"updated",{"before":before,"after":payload.model_dump()});db.commit();return serialize(db,row,True)

@router.post("/{task_id}/complete")
def complete(task_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_task(db,task_id,user)
    if row.status=="Completed": raise HTTPException(status_code=409,detail="Task is already completed")
    row.status="Completed";row.completed_at=datetime.utcnow();row.updated_at=datetime.utcnow();audit(db,row,user,"completed");db.commit();return serialize(db,row)

@router.post("/{task_id}/reopen")
def reopen(task_id:int,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_task(db,task_id,user);row.status="Pending";row.completed_at=None;row.updated_at=datetime.utcnow();audit(db,row,user,"reopened");db.commit();return serialize(db,row)

@router.post("/{task_id}/reschedule")
def reschedule(task_id:int,payload:ReschedulePayload,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    row=get_task(db,task_id,user);before={"start_at":row.start_at,"due_at":row.due_at,"reminder_at":row.reminder_at};row.start_at=payload.start_at;row.due_at=payload.due_at;row.reminder_at=payload.reminder_at;row.reminder_sent_at=None;row.updated_at=datetime.utcnow();audit(db,row,user,"rescheduled",{"before":before,"after":payload.model_dump()});db.commit();return serialize(db,row)

def send_reminder(user,row):
    host=os.getenv("SMTP_HOST");sender=os.getenv("SMTP_FROM_EMAIL") or os.getenv("SMTP_USERNAME")
    if not host or not sender or not user.email:return False
    msg=EmailMessage();msg["From"]=sender;msg["To"]=user.email;msg["Subject"]=f"Task reminder: {row.title}";msg.set_content(f"{row.task_type}: {row.title}\nDue: {row.due_at} UTC\n{row.description or ''}")
    cls=smtplib.SMTP_SSL if os.getenv("SMTP_USE_SSL","false").lower()=="true" else smtplib.SMTP
    with cls(host,int(os.getenv("SMTP_PORT","587")),timeout=20) as server:
        if cls is smtplib.SMTP and os.getenv("SMTP_USE_TLS","true").lower()=="true":server.starttls()
        if os.getenv("SMTP_USERNAME"):server.login(os.getenv("SMTP_USERNAME"),os.getenv("SMTP_PASSWORD") or "")
        server.send_message(msg)
    return True

def deliver_due_reminders(db):
    now=datetime.utcnow();rows=db.query(SalesTask).filter(SalesTask.status=="Pending",SalesTask.reminder_at<=now,SalesTask.reminder_sent_at.is_(None)).all()
    for row in rows:
        user=db.query(User).filter_by(id=row.assigned_to).first()
        try: delivered=send_reminder(user,row)
        except Exception as exc: db.add(TaskAuditLog(task_id=row.id,actor_id=row.created_by or row.assigned_to,action="reminder_failed",details=json.dumps({"error":str(exc)[:180]})));continue
        if delivered: row.reminder_sent_at=now;db.add(TaskAuditLog(task_id=row.id,actor_id=row.created_by or row.assigned_to,action="reminder_delivered",details=json.dumps({"recipient":user.email})))
    if rows:db.commit()
