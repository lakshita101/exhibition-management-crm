from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from io import BytesIO, StringIO
import csv
import base64
import json
import mimetypes
import os
from app import email_transport as smtplib
from pathlib import Path
from email.message import EmailMessage
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_role
from app.models import (Booth, BoothBooking, Client, ClientExhibition, ClientQuotation,
                        DesignRequest, DesignTask, Exhibition, ExhibitionExhibitor, Invoice,
                        InvoiceLineItem, InvoicePayment, Lead, LeadFollowUp, ReportHistory,
                        SalesTask, ScheduledReport, User)
from app.routers.invoices import simple_pdf
from app.routers.leads import build_xlsx
from app.settings_service import get_plain_setting, smtp_settings
from app.storage import read_bytes

router = APIRouter(prefix="/api/reports", tags=["Reports & Analytics"])
ROLES = ["Administrator", "Managing Director", "Sales Manager", "Sales Executive", "Finance Team", "Design Team"]
MANAGERS = ["Administrator", "Sales Manager"]


def branding_details(db: Session):
    company = get_plain_setting(db, "company.name", "Globesctive Exhibition")
    color = get_plain_setting(db, "branding.primary_color", "#2563eb")
    logo = get_plain_setting(db, "branding.logo_url", None)
    logo_data = None
    if logo:
        name = Path(str(logo)).name
        try:
            content = read_bytes("branding_uploads", name)
            mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
            logo_data = f"data:{mime};base64,{base64.b64encode(content).decode()}"
        except FileNotFoundError:
            pass
    return company, color, logo, logo_data

CATALOG = {
    "daily-sales": ("Sales", "Daily Sales Report"), "weekly-sales": ("Sales", "Weekly Sales Report"),
    "monthly-sales": ("Sales", "Monthly Sales Report"), "quarterly-sales": ("Sales", "Quarterly Sales Report"),
    "annual-sales": ("Sales", "Annual Sales Report"), "executive-sales": ("Sales", "Executive-wise Sales"),
    "product-sales": ("Sales", "Product-wise Sales"), "exhibition-revenue": ("Sales", "Exhibition-wise Revenue"),
    "new-leads": ("Leads", "New Leads"), "converted-leads": ("Leads", "Converted Leads"),
    "lost-leads": ("Leads", "Lost Leads"), "follow-up-backlog": ("Leads", "Follow-up Backlog"),
    "lead-ageing": ("Leads", "Lead Ageing Report"), "executive-performance": ("Leads", "Executive Performance"),
    "conversion-ratio": ("Leads", "Conversion Ratio"),
    "new-clients": ("Customers", "New Clients"), "active-clients": ("Customers", "Active Clients"),
    "inactive-clients": ("Customers", "Inactive Clients"), "repeat-customers": ("Customers", "Repeat Customers"),
    "client-history": ("Customers", "Client History"), "customer-lifetime-value": ("Customers", "Customer Lifetime Value"),
    "industry-distribution": ("Customers", "Industry Distribution"),
    "exhibition-revenue-detail": ("Exhibitions", "Exhibition Revenue"), "booth-occupancy": ("Exhibitions", "Booth Occupancy"),
    "available-booths": ("Exhibitions", "Available Booths"), "booked-booths": ("Exhibitions", "Booked Booths"),
    "cancelled-bookings": ("Exhibitions", "Cancelled Bookings"), "exhibitor-participation": ("Exhibitions", "Exhibitor Participation"),
    "invoice-summary": ("Finance", "Invoice Summary"), "outstanding-payments": ("Finance", "Outstanding Payments"),
    "paid-invoices": ("Finance", "Paid Invoices"), "gst-summary": ("Finance", "GST Summary"),
    "tax-report": ("Finance", "Tax Report"), "revenue-forecast": ("Finance", "Revenue Forecast"),
    "collection-report": ("Finance", "Collection Report"),
    "completed-tasks": ("Tasks", "Completed Tasks"), "pending-tasks": ("Tasks", "Pending Tasks"),
    "overdue-tasks": ("Tasks", "Overdue Tasks"), "meeting-report": ("Tasks", "Meeting Report"),
    "follow-up-summary": ("Tasks", "Follow-up Summary"),
    "design-requests": ("Design", "Design Requests"),
    "completed-designs": ("Design", "Completed Designs"),
    "design-revisions": ("Design", "Design Revisions"),
    "design-task-summary": ("Design", "Design Task Summary"),
}

FINANCE_KEYS = {key for key, value in CATALOG.items() if value[0] == "Finance"}


class ReportRequest(BaseModel):
    report_key: str
    filters: dict = Field(default_factory=dict)


class SchedulePayload(ReportRequest):
    export_format: str = "PDF"
    frequency: str
    delivery_time: str = "09:00"
    recipients: list[EmailStr] = Field(min_length=1, max_length=20)
    timezone: str = "Asia/Kolkata"


def allowed_catalog(user):
    items = []
    for key, (category, title) in CATALOG.items():
        if user.role.name == "Finance Team" and category != "Finance": continue
        if user.role.name == "Design Team" and category not in {"Tasks", "Design"}: continue
        if user.role.name == "Sales Executive" and category == "Finance": continue
        items.append({"key": key, "category": category, "title": title})
    return items


def validate_report(key, user):
    if key not in CATALOG or key not in {item["key"] for item in allowed_catalog(user)}:
        raise HTTPException(status_code=403, detail="This report is not available for your role")


def number(value): return float(value or 0)
def iso(value): return value.isoformat() if value else None
def date_value(value): return value.date() if isinstance(value, datetime) else value


def in_range(value, filters):
    value = date_value(value)
    if not value: return not filters.get("date_from") and not filters.get("date_to")
    start = date.fromisoformat(filters["date_from"]) if filters.get("date_from") else None
    end = date.fromisoformat(filters["date_to"]) if filters.get("date_to") else None
    return (not start or value >= start) and (not end or value <= end)


def role_lead_query(db, user):
    query = db.query(Lead)
    if user.role.name == "Sales Executive": query = query.filter(or_(Lead.assigned_to == user.id, Lead.assigned_to.is_(None)))
    return query


def role_client_query(db, user):
    query = db.query(Client)
    if user.role.name == "Sales Executive": query = query.filter(or_(Client.assigned_to == user.id, Client.assigned_to.is_(None)))
    return query


def role_invoice_query(db, user):
    query = db.query(Invoice)
    if user.role.name == "Sales Executive": query = query.join(Client).filter(Client.assigned_to == user.id)
    return query


def match_common(row, filters):
    mappings = {"exhibition_id": "exhibition_id", "sales_executive_id": "executive_id", "client_id": "client_id",
                "industry": "industry", "country": "country", "lead_source": "lead_source", "payment_status": "payment_status"}
    for filter_key, row_key in mappings.items():
        wanted = filters.get(filter_key)
        if wanted not in (None, ""):
            actual = row.get(row_key)
            if filter_key in {"industry", "country", "lead_source", "payment_status"}:
                if str(actual or "").strip().casefold() != str(wanted).strip().casefold(): return False
            elif str(actual or "") != str(wanted): return False
    return in_range(row.get("date"), filters)


def payment_state(db,invoice):
    payments=db.query(InvoicePayment).filter_by(invoice_id=invoice.id).order_by(InvoicePayment.id.desc()).all()
    if payments and all(row.status=="Refunded" for row in payments): return "Refunded"
    if payments and payments[0].status=="Failed" and number(invoice.paid_amount)==0: return "Failed"
    if invoice.status == "Cancelled": return "Failed"
    if number(invoice.paid_amount) >= number(invoice.amount) and number(invoice.amount) > 0: return "Paid"
    if number(invoice.paid_amount) > 0: return "Partial"
    return "Pending"


def invoice_rows(db, user):
    rows = []
    for item in role_invoice_query(db, user).all():
        client = item.client
        quote = db.query(ClientQuotation).filter_by(id=item.quotation_id).first() if item.quotation_id else None
        exhibition = db.query(Exhibition).filter_by(id=quote.exhibition_id).first() if quote and quote.exhibition_id else None
        rows.append({"id": item.id, "reference": item.invoice_number, "date": item.invoice_date or item.issued_at,
                     "client_id": item.client_id, "client": client.company_name if client else "—", "industry": client.industry if client else None,
                     "country": client.country if client else None, "executive_id": client.assigned_to if client else None,
                     "executive": client.assignee.name if client and client.assignee else "Not assigned",
                     "exhibition_id": exhibition.id if exhibition else None, "exhibition": exhibition.name if exhibition else item.exhibition or "—",
                     "status": item.status, "payment_status": payment_state(db,item), "subtotal": number(item.subtotal),
                     "gst": number(item.gst_amount), "discount": number(item.discount), "total": number(item.amount),
                     "paid": number(item.paid_amount), "outstanding": max(number(item.amount)-number(item.paid_amount), 0),
                     "due_date": iso(item.due_date)})
    return rows


def product_rows(db, user):
    invoices={row["id"]:row for row in invoice_rows(db,user)};rows=[]
    for line,invoice in db.query(InvoiceLineItem,Invoice).join(Invoice,InvoiceLineItem.invoice_id==Invoice.id).all():
        base=invoices.get(invoice.id)
        if not base: continue
        row=dict(base);row.update({"id":line.id,"reference":invoice.invoice_number,"product":line.description,
            "quantity":number(line.quantity),"unit_price":number(line.unit_price),"total":number(line.line_total),
            "paid":round(number(line.line_total)*(base["paid"]/base["total"]),2) if base["total"] else 0,
            "outstanding":round(number(line.line_total)*(base["outstanding"]/base["total"]),2) if base["total"] else 0})
        rows.append(row)
    return rows


def forecast_rows(db, user):
    """Open invoice balances plus open quotations that have not produced an invoice."""
    rows=[]
    for base in invoice_rows(db,user):
        if base["status"]=="Cancelled" or base["outstanding"]<=0: continue
        row=dict(base);row.update({"forecast_source":"Outstanding invoice","total":base["outstanding"],"paid":0,"outstanding":base["outstanding"]})
        rows.append(row)
    invoiced_quote_ids={value for (value,) in db.query(Invoice.quotation_id).filter(Invoice.quotation_id.isnot(None)).all()}
    query=db.query(ClientQuotation).join(Client)
    if user.role.name=="Sales Executive": query=query.filter(Client.assigned_to==user.id)
    for quote in query.filter(ClientQuotation.status.in_(["Draft","Pending Approval","Approved","Sent","Accepted"])).all():
        if quote.id in invoiced_quote_ids: continue
        client=db.query(Client).filter_by(id=quote.client_id).first();exhibition=db.query(Exhibition).filter_by(id=quote.exhibition_id).first() if quote.exhibition_id else None
        rows.append({"id":f"quote-{quote.id}","reference":quote.quotation_number,"date":quote.expiry_date or quote.issue_date,
          "forecast_source":"Open quotation","client_id":quote.client_id,"client":client.company_name if client else "—",
          "industry":client.industry if client else None,"country":client.country if client else None,
          "executive_id":quote.sales_executive_id or (client.assigned_to if client else None),
          "executive":client.assignee.name if client and client.assignee else "Not assigned",
          "exhibition_id":quote.exhibition_id,"exhibition":exhibition.name if exhibition else "—","status":quote.status,
          "payment_status":"Pending","subtotal":number(quote.subtotal),"gst":number(quote.gst_amount),"discount":number(quote.discount),
          "total":number(quote.amount),"paid":0,"outstanding":number(quote.amount),"due_date":iso(quote.expiry_date)})
    return rows


def lead_rows(db, user):
    rows=[]
    now=datetime.utcnow()
    for item in role_lead_query(db,user).filter(Lead.is_archived.is_(False)).all():
        age=max((now-(item.created_at or now)).days,0); bucket="0–7 days" if age<=7 else "8–14 days" if age<=14 else "15–21 days" if age<=21 else "22–28 days" if age<=28 else "29+ days"
        rows.append({"id":item.id,"reference":item.lead_code,"date":item.created_at,"company":item.company_name,"contact":item.contact_person,
                     "executive_id":item.assigned_to,"executive":item.assignee.name if item.assignee else "Not assigned","industry":item.industry,
                     "country":item.country,"lead_source":item.source,"status":item.status,"expected_revenue":number(item.expected_revenue),
                     "age_days":age,"age_bucket":bucket,"follow_up":iso(item.follow_up_date),"exhibition":item.exhibition})
    return rows


def client_rows(db,user):
    invoice_data=invoice_rows(db,user); totals=defaultdict(float); counts=defaultdict(int)
    for invoice in invoice_data: totals[invoice["client_id"]]+=invoice["paid"]; counts[invoice["client_id"]]+=1
    rows=[]
    for item in role_client_query(db,user).filter(Client.is_archived.is_(False)).all():
        rows.append({"id":item.id,"reference":item.client_code,"date":item.created_at,"client_id":item.id,"company":item.company_name,
                     "executive_id":item.assigned_to,"executive":item.assignee.name if item.assignee else "Not assigned","industry":item.industry,
                     "country":item.country,"status":item.status,"repeat":bool(item.is_repeat_customer or counts[item.id]>1),
                     "invoice_count":counts[item.id],"lifetime_value":round(totals[item.id],2)})
    return rows


def booth_rows(db,user):
    query=db.query(Booth)
    if user.role.name=="Sales Executive": query=query.filter(or_(Booth.sales_executive_id==user.id,Booth.sales_executive_id.is_(None)))
    rows=[]
    for item in query.all():
        rows.append({"id":item.id,"reference":item.booth_code,"date":item.updated_at or item.created_at,"booth_number":item.booth_number,
                     "exhibition_id":item.exhibition_id,"exhibition":item.exhibition.name if item.exhibition else "—","industry":item.exhibition.industry if item.exhibition else None,
                     "country":item.exhibition.country if item.exhibition else None,"client_id":item.assigned_client_id,
                     "client":item.assigned_client.company_name if item.assigned_client else "—","executive_id":item.sales_executive_id,
                     "executive":item.sales_executive.name if item.sales_executive else "Not assigned","status":item.booking_status,
                     "area":number(item.area),"total":number(item.final_price),"archived":item.is_archived})
    return rows


def exhibitor_rows(db,user):
    allowed_clients={row.id for row in role_client_query(db,user).all()};rows=[]
    for item,exhibition in db.query(ExhibitionExhibitor,Exhibition).join(Exhibition).all():
        if user.role.name=="Sales Executive" and item.client_id not in allowed_clients: continue
        client=db.query(Client).filter_by(id=item.client_id).first() if item.client_id else None
        rows.append({"id":item.id,"reference":item.stand_number or f"EXHIBITOR-{item.id:06d}","date":item.created_at,
          "company":item.company_name,"contact":item.contact_person,"status":item.status,"exhibition_id":item.exhibition_id,
          "exhibition":exhibition.name,"industry":client.industry if client else exhibition.industry,"country":client.country if client else exhibition.country,
          "client_id":item.client_id,"client":client.company_name if client else item.company_name,"executive_id":client.assigned_to if client else None,
          "executive":client.assignee.name if client and client.assignee else "Not assigned"})
    return rows


def task_rows(db,user):
    if user.role.name == "Design Team":
        query=db.query(DesignTask).filter(DesignTask.assigned_to==user.id)
        now=datetime.utcnow();rows=[]
        for item in query.all():
            request=db.query(DesignRequest).filter_by(id=item.design_request_id).first()
            client=request.client if request else None
            rows.append({"id":item.id,"reference":item.task_code,"date":item.completed_at or item.deadline,
                         "title":item.title,"type":"Design Task","priority":"—","status":item.status,
                         "overdue":item.status!="Completed" and item.deadline<now,"executive_id":item.assigned_to,
                         "executive":item.assignee.name if item.assignee else "Not assigned",
                         "client_id":client.id if client else None,"client":client.company_name if client else "—",
                         "industry":client.industry if client else None,"country":client.country if client else None,
                         "design_request":request.request_code if request else "—"})
        return rows
    query=db.query(SalesTask)
    if user.role.name=="Sales Executive": query=query.filter(SalesTask.assigned_to==user.id)
    now=datetime.utcnow();rows=[]
    for item in query.all():
        client=db.query(Client).filter_by(id=item.client_id).first() if item.client_id else None
        ex=db.query(Exhibition).filter_by(id=item.exhibition_id).first() if item.exhibition_id else None
        rows.append({"id":item.id,"reference":item.task_code,"date":item.due_at,"title":item.title,"type":item.task_type,
                     "priority":item.priority,"status":item.status,"overdue":item.status!="Completed" and item.due_at<now,
                     "executive_id":item.assigned_to,"executive":item.assignee.name if item.assignee else "Not assigned",
                     "client_id":item.client_id,"client":client.company_name if client else "—","industry":client.industry if client else None,
                     "country":client.country if client else None,"exhibition_id":item.exhibition_id,"exhibition":ex.name if ex else item.exhibition or "—"})
    return rows


def design_rows(db,user):
    query=db.query(DesignRequest)
    if user.role.name=="Design Team":
        assigned_task=db.query(DesignTask.design_request_id).filter(DesignTask.assigned_to==user.id)
        query=query.filter(or_(DesignRequest.assigned_designer_id==user.id,DesignRequest.id.in_(assigned_task)))
    rows=[]
    for item in query.all():
        client=item.client
        tasks=db.query(DesignTask).filter_by(design_request_id=item.id).all()
        rows.append({"id":item.id,"reference":item.request_code,"date":item.completed_at or item.approved_at or item.updated_at,
                     "company":client.company_name if client else "—","client_id":item.client_id,
                     "client":client.company_name if client else "—","industry":client.industry if client else None,
                     "country":client.country if client else None,"status":item.status,"stage":item.current_stage,
                     "designer":item.assigned_designer.name if item.assigned_designer else "Unassigned",
                     "tasks":len(tasks),"completed_tasks":sum(task.status=="Completed" for task in tasks),
                     "approved_at":item.approved_at,"completed_at":item.completed_at})
    return rows


def aggregate(rows, field, value_field=None):
    values=defaultdict(float)
    for row in rows: values[str(row.get(field) or "Unspecified")]+=number(row.get(value_field)) if value_field else 1
    return [{"label":key,"value":round(value,2)} for key,value in sorted(values.items(),key=lambda x:x[1],reverse=True)]


def period_label(value, frequency):
    value=date_value(value)
    if not value: return "No date"
    if frequency=="day": return value.isoformat()
    if frequency=="week":
        year,week,_=value.isocalendar();return f"{year}-W{week:02d}"
    if frequency=="month": return value.strftime("%Y-%m")
    if frequency=="quarter": return f"{value.year}-Q{((value.month-1)//3)+1}"
    return str(value.year)


def run_report(db,user,key,filters,include_comparison=True):
    validate_report(key,user); category,title=CATALOG[key]
    if key=="product-sales": rows=product_rows(db,user)
    elif key=="revenue-forecast": rows=forecast_rows(db,user)
    elif key=="exhibitor-participation": rows=exhibitor_rows(db,user)
    elif category in {"Sales","Finance"}: rows=invoice_rows(db,user)
    elif category=="Leads": rows=lead_rows(db,user)
    elif category=="Customers": rows=client_rows(db,user)
    elif category=="Exhibitions": rows=booth_rows(db,user)
    elif category=="Design": rows=task_rows(db,user) if key=="design-task-summary" else design_rows(db,user)
    else: rows=task_rows(db,user)
    rows=[row for row in rows if match_common(row,filters)]

    if key=="new-leads": rows=[r for r in rows if r["status"]=="New"]
    elif key=="converted-leads": rows=[r for r in rows if r["status"]=="Converted"]
    elif key=="lost-leads": rows=[r for r in rows if r["status"]=="Lost"]
    elif key=="follow-up-backlog": rows=[r for r in rows if r.get("follow_up") and datetime.fromisoformat(r["follow_up"])<datetime.utcnow() and r["status"] not in {"Converted","Lost"}]
    elif key=="new-clients": rows=[r for r in rows if in_range(r["date"],filters)]
    elif key=="active-clients": rows=[r for r in rows if r["status"]=="Active"]
    elif key=="inactive-clients": rows=[r for r in rows if r["status"]=="Inactive"]
    elif key=="repeat-customers": rows=[r for r in rows if r["repeat"]]
    elif key=="available-booths": rows=[r for r in rows if r["status"]=="Available" and not r["archived"]]
    elif key=="booked-booths": rows=[r for r in rows if r["status"] in {"Reserved","Payment Pending","Booked","Confirmed","Occupied","Completed"}]
    elif key=="cancelled-bookings": rows=[r for r in rows if r["status"]=="Cancelled"]
    elif key=="outstanding-payments": rows=[r for r in rows if r["outstanding"]>0 and r["status"]!="Cancelled"]
    elif key=="paid-invoices": rows=[r for r in rows if r["payment_status"]=="Paid"]
    elif key=="collection-report": rows=[r for r in rows if r["paid"]>0]
    elif key=="completed-tasks": rows=[r for r in rows if r["status"]=="Completed"]
    elif key=="pending-tasks": rows=[r for r in rows if r["status"]!="Completed"]
    elif key=="overdue-tasks": rows=[r for r in rows if r["overdue"]]
    elif key=="meeting-report": rows=[r for r in rows if r["type"]=="Meeting"]
    elif key=="follow-up-summary": rows=[r for r in rows if r["type"] in {"Follow-up","Call","Reminder"}]
    elif key=="completed-designs": rows=[r for r in rows if r["status"]=="Completed"]
    elif key=="design-revisions": rows=[r for r in rows if r["stage"]=="Revision"]

    if category in {"Sales","Finance"}:
        metrics=[{"label":"Records","value":len(rows)},{"label":"Total","value":round(sum(r["total"] for r in rows),2)},
                 {"label":"Collected","value":round(sum(r["paid"] for r in rows),2)},{"label":"Outstanding","value":round(sum(r["outstanding"] for r in rows),2)}]
        periods={"daily-sales":"day","weekly-sales":"week","monthly-sales":"month","quarterly-sales":"quarter","annual-sales":"year"}
        if key in periods:
            for row in rows: row["period"]=period_label(row.get("date"),periods[key])
        group="period" if key in periods else "product" if key=="product-sales" else "exhibition" if key in {"exhibition-revenue","exhibition-revenue-detail"} else "executive" if key=="executive-sales" else "payment_status" if category=="Finance" else "status"
        chart=aggregate(rows,group,"total" if group in {"period","product","exhibition","executive"} else None)
    elif category=="Leads":
        converted=sum(r["status"]=="Converted" for r in rows);metrics=[{"label":"Leads","value":len(rows)},{"label":"Expected revenue","value":round(sum(r["expected_revenue"] for r in rows),2)},
          {"label":"Converted","value":converted},{"label":"Conversion ratio","value":round(converted/len(rows)*100,2) if rows else 0}]
        chart=aggregate(rows,"age_bucket" if key=="lead-ageing" else "executive" if key=="executive-performance" else "status")
    elif category=="Customers":
        metrics=[{"label":"Clients","value":len(rows)},{"label":"Active","value":sum(r["status"]=="Active" for r in rows)},
                 {"label":"Repeat","value":sum(r["repeat"] for r in rows)},{"label":"Lifetime value","value":round(sum(r["lifetime_value"] for r in rows),2)}]
        chart=aggregate(rows,"industry" if key=="industry-distribution" else "status","lifetime_value" if key=="customer-lifetime-value" else None)
    elif category=="Exhibitions" and key=="exhibitor-participation":
        metrics=[{"label":"Exhibitors","value":len(rows)},{"label":"Exhibitions","value":len({r['exhibition_id'] for r in rows})},
                 {"label":"Active","value":sum(r['status']=='Active' for r in rows)},{"label":"Countries","value":len({r['country'] for r in rows if r.get('country')})}]
        chart=aggregate(rows,"exhibition")
    elif category=="Exhibitions":
        occupied=sum(r["area"] for r in rows if r["status"] not in {"Available","Cancelled"}); total=sum(r["area"] for r in rows if not r["archived"])
        metrics=[{"label":"Booths","value":len(rows)},{"label":"Total area (m²)","value":round(total,2)},
                 {"label":"Occupied area (m²)","value":round(occupied,2)},{"label":"Occupancy %","value":round(occupied/total*100,2) if total else 0}]
        chart=aggregate(rows,"exhibition","area" if key=="booth-occupancy" else "total")
    elif category=="Design" and key!="design-task-summary":
        metrics=[{"label":"Design requests","value":len(rows)},
                 {"label":"Completed","value":sum(r["status"]=="Completed" for r in rows)},
                 {"label":"In progress","value":sum(r["status"] not in {"Completed","Rejected"} for r in rows)},
                 {"label":"Rejected","value":sum(r["status"]=="Rejected" for r in rows)}]
        chart=aggregate(rows,"stage")
    else:
        metrics=[{"label":"Tasks","value":len(rows)},{"label":"Completed","value":sum(r["status"]=="Completed" for r in rows)},
                 {"label":"Pending","value":sum(r["status"]!="Completed" for r in rows)},{"label":"Overdue","value":sum(r["overdue"] for r in rows)}]
        chart=aggregate(rows,"status")
    chart_types={"lead-ageing":"heatmap","conversion-ratio":"funnel","industry-distribution":"pie","revenue-forecast":"area"}
    if key in {"daily-sales","weekly-sales","monthly-sales","quarterly-sales","annual-sales"}: chart_type="line"
    else: chart_type=chart_types.get(key,"bar")
    result={"report_key":key,"title":title,"category":category,"generated_at":datetime.utcnow().isoformat(),"metrics":metrics,"chart":chart,"chart_type":chart_type,"rows":rows,"row_count":len(rows)}
    if include_comparison and filters.get("date_from") and filters.get("date_to"):
        current_start=date.fromisoformat(filters["date_from"]);current_end=date.fromisoformat(filters["date_to"])
        if current_end<current_start: raise HTTPException(status_code=422,detail="End date must be on or after start date")
        span=(current_end-current_start).days+1;previous_end=current_start-timedelta(days=1);previous_start=previous_end-timedelta(days=span-1)
        previous_filters={**filters,"date_from":previous_start.isoformat(),"date_to":previous_end.isoformat()}
        previous=run_report(db,user,key,previous_filters,False)
        previous_by_label={item["label"]:item["value"] for item in previous["metrics"]}
        result["comparison"]={"current_period":{"from":current_start.isoformat(),"to":current_end.isoformat()},"previous_period":{"from":previous_start.isoformat(),"to":previous_end.isoformat()},"metrics":[{"label":item["label"],"current":item["value"],"previous":previous_by_label.get(item["label"],0),"change":round(number(item["value"])-number(previous_by_label.get(item["label"],0)),2),"change_percent":round((number(item["value"])-number(previous_by_label.get(item["label"],0)))/abs(number(previous_by_label.get(item["label"],0)))*100,2) if number(previous_by_label.get(item["label"],0)) else None} for item in metrics]}
    return result


@router.get("/catalog")
def catalog(user:User=Depends(require_role(ROLES))): return allowed_catalog(user)


@router.get("/filter-options")
def filter_options(user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    clients=role_client_query(db,user).filter(Client.is_archived.is_(False)).order_by(Client.company_name).all()
    executives=db.query(User).join(User.role).filter(User.is_active.is_(True)).all()
    available={"date_from","date_to","exhibition_id","sales_executive_id","client_id","industry","country","lead_source","payment_status"}
    if user.role.name=="Design Team": available={"date_from","date_to","client_id","industry","country"}
    elif user.role.name=="Sales Executive": available.discard("payment_status")
    elif user.role.name=="Finance Team": available.discard("lead_source")
    clean_options=lambda values: sorted({str(value).strip() for value in values if value and str(value).strip()},key=str.casefold)
    return {"available_filters":sorted(available),"exhibitions":[{"id":x.id,"name":x.name} for x in db.query(Exhibition).order_by(Exhibition.name).all()],
            "executives":[{"id":x.id,"name":x.name} for x in executives if x.role.name=="Sales Executive"],
            "clients":[{"id":x.id,"name":x.company_name} for x in clients],
            "industries":clean_options(x.industry for x in clients),"countries":clean_options(x.country for x in clients),
            "lead_sources":clean_options(x.source for x in role_lead_query(db,user).all()),
            "payment_statuses":["Pending","Partial","Paid","Failed","Refunded"]}


@router.post("/run")
def run(payload:ReportRequest,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)): return run_report(db,user,payload.report_key,payload.filters)


def export_rows(result):
    keys=[]
    for row in result["rows"]:
        for key in row:
            if key not in {"id","executive_id","client_id","exhibition_id","archived"} and key not in keys: keys.append(key)
    return keys, [[row.get(key,"") for key in keys] for row in result["rows"]]


@router.post("/export/{format_name}")
def export_report(format_name:str,payload:ReportRequest,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    fmt=format_name.lower();
    if fmt not in {"pdf","xlsx","csv","doc"}: raise HTTPException(status_code=422,detail="Supported formats are PDF, Excel, CSV and Word")
    result=run_report(db,user,payload.report_key,payload.filters);headers,rows=export_rows(result)
    history=ReportHistory(report_key=payload.report_key,report_title=result["title"],filters_json=json.dumps(payload.filters),snapshot_json=json.dumps(result,default=str),export_format=fmt.upper(),requested_by=user.id,row_count=len(rows))
    db.add(history);db.flush();history.report_code=f"RPT-{history.id:06d}";db.commit()
    company,color,logo,logo_data=branding_details(db)
    branding=[company]+[result["title"],f"Generated: {datetime.now().isoformat(timespec='seconds')}",f"Generated by: {user.name}",""]
    filename=f"{payload.report_key}-{datetime.now().strftime('%Y%m%d-%H%M')}.{fmt}"
    if fmt=="csv":
        output=StringIO();writer=csv.writer(output);writer.writerow([company]);writer.writerow(headers);writer.writerows(rows)
        return StreamingResponse(BytesIO(output.getvalue().encode("utf-8-sig")),media_type="text/csv",headers={"Content-Disposition":f'attachment; filename="{filename}"'})
    if fmt=="xlsx":
        return StreamingResponse(build_xlsx([[company],[result["title"]],headers]+rows),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":f'attachment; filename="{filename}"'})
    if fmt=="pdf":
        lines=branding+[" | ".join(str(x) for x in headers)]+[" | ".join(str(x) for x in row) for row in rows]
        return StreamingResponse(BytesIO(simple_pdf(lines)),media_type="application/pdf",headers={"Content-Disposition":f'attachment; filename="{filename}"'})
    logo_html=f'<img src="{logo_data}" alt="Company logo" style="max-height:70px">' if logo_data else ''
    html=f"<html><body>{logo_html}<h1 style='color:{color}'>{company}</h1><h2>{result['title']}</h2><p>Generated by {user.name}</p><table border='1'><tr>{''.join(f'<th>{x}</th>' for x in headers)}</tr>{''.join('<tr>'+''.join(f'<td>{x}</td>' for x in row)+'</tr>' for row in rows)}</table></body></html>"
    return HTMLResponse(html,headers={"Content-Disposition":f'attachment; filename="{filename}"'},media_type="application/msword")


@router.get("/history")
def history(user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    query=db.query(ReportHistory)
    if user.role.name not in MANAGERS: query=query.filter(ReportHistory.requested_by==user.id)
    return [{"id":x.id,"code":x.report_code,"report_key":x.report_key,"title":x.report_title,"format":x.export_format,"row_count":x.row_count,
             "generated_at":x.generated_at.isoformat(),"requested_by":x.requester.name} for x in query.order_by(ReportHistory.generated_at.desc()).limit(100).all()]


@router.get("/history/{history_id}/download")
def download_history(history_id:int,user:User=Depends(require_role(ROLES)),db:Session=Depends(get_db)):
    item=db.query(ReportHistory).filter_by(id=history_id).first()
    if not item or (user.role.name not in MANAGERS and item.requested_by!=user.id): raise HTTPException(status_code=404,detail="Historical report not found")
    if not item.snapshot_json: raise HTTPException(status_code=410,detail="This legacy history entry has no permanent snapshot")
    result=json.loads(item.snapshot_json);headers,rows=export_rows(result);fmt=item.export_format.lower();filename=f"{item.report_code}.{fmt.lower()}";company,color,logo,logo_data=branding_details(db)
    if fmt=="csv":
        output=StringIO();writer=csv.writer(output);writer.writerow([company]);writer.writerow(headers);writer.writerows(rows)
        return StreamingResponse(BytesIO(output.getvalue().encode("utf-8-sig")),media_type="text/csv",headers={"Content-Disposition":f'attachment; filename="{filename}"'})
    if fmt=="xlsx": return StreamingResponse(build_xlsx([[company],[item.report_title],headers]+rows),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":f'attachment; filename="{filename}"'})
    if fmt=="pdf":
        lines=[company,item.report_title,""]+[" | ".join(headers)]+[" | ".join(str(x) for x in row) for row in rows]
        return StreamingResponse(BytesIO(simple_pdf(lines)),media_type="application/pdf",headers={"Content-Disposition":f'attachment; filename="{filename}"'})
    logo_html=f'<img src="{logo_data}" alt="Company logo" style="max-height:70px">' if logo_data else ''
    html=f"<html><body>{logo_html}<h1 style='color:{color}'>{company}</h1><h2>{item.report_title}</h2><table border='1'><tr>{''.join(f'<th>{x}</th>' for x in headers)}</tr>{''.join('<tr>'+''.join(f'<td>{x}</td>' for x in row)+'</tr>' for row in rows)}</table></body></html>"
    return HTMLResponse(html,headers={"Content-Disposition":f'attachment; filename="{filename}"'},media_type="application/msword")


@router.get("/schedules")
def schedules(user:User=Depends(require_role(MANAGERS)),db:Session=Depends(get_db)):
    query=db.query(ScheduledReport)
    if user.role.name=="Sales Manager": query=query.filter(ScheduledReport.created_by==user.id)
    return [{"id":x.id,"code":x.schedule_code,"report_key":x.report_key,"frequency":x.frequency,"delivery_time":x.delivery_time,
             "recipients":x.recipients.split(","),"format":x.export_format,"active":x.is_active,"status":x.schedule_status or ("Active" if x.is_active else "Paused"),"next_run_at":iso(x.next_run_at)} for x in query.all()]


@router.post("/schedules",status_code=201)
def create_schedule(payload:SchedulePayload,user:User=Depends(require_role(MANAGERS)),db:Session=Depends(get_db)):
    validate_report(payload.report_key,user)
    if payload.frequency not in {"Daily","Weekly","Monthly","Quarterly"}: raise HTTPException(status_code=422,detail="Invalid schedule frequency")
    item=ScheduledReport(report_key=payload.report_key,filters_json=json.dumps(payload.filters),export_format=payload.export_format.upper(),frequency=payload.frequency,
      delivery_time=payload.delivery_time,recipients=",".join(str(address).strip().lower() for address in payload.recipients),timezone=payload.timezone,created_by=user.id,
      schedule_status="Active",next_run_at=next_schedule_run(payload.frequency,payload.delivery_time,payload.timezone))
    db.add(item);db.flush();item.schedule_code=f"RPT-SCH-{item.id:06d}";db.commit();return {"id":item.id,"code":item.schedule_code}


def owned_schedule(db,schedule_id,user):
    item=db.query(ScheduledReport).filter_by(id=schedule_id).first()
    if not item or (user.role.name=="Sales Manager" and item.created_by!=user.id): raise HTTPException(status_code=404,detail="Schedule not found")
    return item


def next_schedule_run(frequency,delivery_time,timezone_name,after=None):
    try: zone=ZoneInfo(timezone_name)
    except Exception as exc: raise HTTPException(status_code=422,detail="Invalid schedule timezone") from exc
    try: hour,minute=(int(part) for part in delivery_time.split(":"))
    except (TypeError,ValueError) as exc: raise HTTPException(status_code=422,detail="Delivery time must use HH:MM") from exc
    if not (0<=hour<=23 and 0<=minute<=59): raise HTTPException(status_code=422,detail="Delivery time must use HH:MM")
    base=(after or datetime.utcnow()).replace(tzinfo=ZoneInfo("UTC")).astimezone(zone)
    candidate=base.replace(hour=hour,minute=minute,second=0,microsecond=0)
    if candidate<=base:
        if frequency=="Daily": candidate+=timedelta(days=1)
        elif frequency=="Weekly": candidate+=timedelta(days=7)
        else:
            months=1 if frequency=="Monthly" else 3
            month_index=candidate.year*12+candidate.month-1+months
            year,month=divmod(month_index,12);month+=1
            while True:
                try: candidate=candidate.replace(year=year,month=month);break
                except ValueError: candidate-=timedelta(days=1)
    return candidate.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


@router.patch("/schedules/{schedule_id}/{action}")
def update_schedule(schedule_id:int,action:str,user:User=Depends(require_role(MANAGERS)),db:Session=Depends(get_db)):
    item=owned_schedule(db,schedule_id,user)
    transitions={"pause":("Paused",False),"resume":("Active",True),"disable":("Disabled",False),"enable":("Active",True)}
    if action not in transitions: raise HTTPException(status_code=422,detail="Action must be pause, resume, disable or enable")
    item.schedule_status,item.is_active=transitions[action];db.commit();return {"active":item.is_active,"status":item.schedule_status}


@router.delete("/schedules/{schedule_id}",status_code=204)
def delete_schedule(schedule_id:int,user:User=Depends(require_role(MANAGERS)),db:Session=Depends(get_db)):
    item=owned_schedule(db,schedule_id,user);item.is_active=False;item.schedule_status="Disabled";db.flush();db.delete(item);db.commit()


def process_scheduled_reports(db):
    """Generate and email due manager schedules from the existing background worker."""
    now=datetime.utcnow()
    for item in db.query(ScheduledReport).filter(ScheduledReport.is_active.is_(True),ScheduledReport.schedule_status=="Active",ScheduledReport.next_run_at<=now).all():
        try:
            user=db.query(User).filter_by(id=item.created_by).first()
            if not user: raise RuntimeError("Schedule owner no longer exists")
            result=run_report(db,user,item.report_key,json.loads(item.filters_json or "{}"));headers,rows=export_rows(result)
            company,color,logo,logo_data=branding_details(db)
            lines=[company,result["title"],f"Generated: {now.isoformat(timespec='seconds')}",""]
            lines+=[" | ".join(headers)]+[" | ".join(str(x) for x in row) for row in rows]
            fmt=item.export_format.upper()
            if fmt=="XLSX": attachment=build_xlsx([[company],[result["title"]],headers]+rows).getvalue();mime=("application","vnd.openxmlformats-officedocument.spreadsheetml.sheet");extension="xlsx"
            elif fmt=="CSV":
                output=StringIO();writer=csv.writer(output);writer.writerow([company]);writer.writerow(headers);writer.writerows(rows)
                attachment=output.getvalue().encode("utf-8-sig");mime=("text","csv");extension="csv"
            elif fmt=="DOC":
                logo_html=f'<img src="{logo_data}" alt="Company logo" style="max-height:70px">' if logo_data else ''
                attachment=(f"<html><body>{logo_html}<h1 style='color:{color}'>"+company+"</h1><h2>"+result["title"]+"</h2><table border='1'><tr>"+"".join(f"<th>{x}</th>" for x in headers)+"</tr>"+"".join("<tr>"+"".join(f"<td>{x}</td>" for x in row)+"</tr>" for row in rows)+"</table></body></html>").encode();mime=("application","msword");extension="doc"
            else: attachment=simple_pdf(lines);mime=("application","pdf");extension="pdf"
            config=smtp_settings(db);host=config["host"];sender=config["sender"]
            if not host or not sender: raise RuntimeError("SMTP is not configured")
            message=EmailMessage();message["From"]=sender;message["To"]=item.recipients;message["Subject"]=f"Scheduled report: {result['title']}"
            message.set_content(f"Your scheduled {result['title']} is attached. Generated {now.isoformat(timespec='seconds')}.")
            message.add_attachment(attachment,maintype=mime[0],subtype=mime[1],filename=f"{item.report_key}.{extension}")
            use_ssl=config["use_ssl"];smtp_class=smtplib.SMTP_SSL if use_ssl else smtplib.SMTP
            with smtp_class(host,config["port"],timeout=20) as server:
                if not use_ssl and config["use_tls"]: server.starttls()
                if config["username"]: server.login(config["username"],config["password"] or "")
                server.send_message(message)
            item.last_status="Delivered";item.last_error=None
        except Exception as exc:
            item.last_status="Failed";item.last_error=str(exc)[:1000]
        item.last_run_at=now
        item.next_run_at=next_schedule_run(item.frequency,item.delivery_time,item.timezone,now)
    db.commit()
