from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, case, func
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_role
from app.models import Client, Exhibition, Invoice, Lead, Role, SalesTask, User
from app.schemas import DashboardResponse

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])
ACTIVE_LEAD_STATUSES = ("Active", "Assigned", "Contacted", "Follow-up", "Meeting Scheduled", "Brief", "Design Request", "Design Approved", "Negotiation")
CONVERTED_LEAD_STATUSES = ("Converted", "Won")


def apply_filters(query, model, start_date: date | None, end_date: date | None, exhibition: str | None, date_column=None):
    column = date_column or model.created_at
    if start_date:
        query = query.filter(column >= datetime.combine(start_date, time.min))
    if end_date:
        query = query.filter(column < datetime.combine(end_date + timedelta(days=1), time.min))
    if exhibition and exhibition != "all" and hasattr(model, "exhibition"):
        query = query.filter(model.exhibition == exhibition)
    return query


@router.get("/summary", response_model=DashboardResponse)
def dashboard_summary(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    exhibition: str | None = Query(default=None),
    _current_user: User = Depends(require_role(["Sales Manager"])),
    db: Session = Depends(get_db),
):
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="Start date must be on or before end date")

    lead_query = apply_filters(db.query(Lead).filter(Lead.is_archived.is_(False)), Lead, start_date, end_date, exhibition)
    lead_totals = lead_query.with_entities(
        func.count(Lead.id),
        func.sum(case((Lead.status.in_(ACTIVE_LEAD_STATUSES), 1), else_=0)),
        func.sum(case((Lead.status == "New", 1), else_=0)),
        func.sum(case((Lead.status == "Lost", 1), else_=0)),
        func.sum(case((Lead.status.in_(CONVERTED_LEAD_STATUSES), 1), else_=0)),
    ).one()
    sales = {
        "total_leads": lead_totals[0] or 0,
        "active_leads": lead_totals[1] or 0,
        "new_leads": lead_totals[2] or 0,
        "lost_leads": lead_totals[3] or 0,
        "converted_leads": lead_totals[4] or 0,
    }

    client_query = apply_filters(db.query(Client).filter(Client.is_archived.is_(False)), Client, start_date, end_date, exhibition)
    client_totals = client_query.with_entities(
        func.count(Client.id),
        func.sum(case((Client.status == "Active", 1), else_=0)),
        func.sum(case((Client.is_repeat_customer.is_(True), 1), else_=0)),
    ).one()
    customers = {
        "total_clients": client_totals[0] or 0,
        "active_clients": client_totals[1] or 0,
        "new_clients": client_totals[0] or 0,
        "repeat_customers": client_totals[2] or 0,
    }

    today = date.today()
    exhibition_query = db.query(Exhibition).filter(Exhibition.is_archived.is_(False))
    if start_date:
        exhibition_query = exhibition_query.filter(Exhibition.end_date >= start_date)
    if end_date:
        exhibition_query = exhibition_query.filter(Exhibition.start_date <= end_date)
    if exhibition and exhibition != "all":
        exhibition_query = exhibition_query.filter(Exhibition.name == exhibition)
    exhibition_rows = exhibition_query.all()
    exhibitions_summary = {
        "upcoming_exhibitions": sum(item.start_date > today for item in exhibition_rows),
        "ongoing_exhibitions": sum(item.start_date <= today <= item.end_date for item in exhibition_rows),
        "completed_exhibitions": sum(item.end_date < today for item in exhibition_rows),
    }

    invoice_query = apply_filters(db.query(Invoice), Invoice, start_date, end_date, exhibition, Invoice.issued_at)
    invoice_totals = invoice_query.with_entities(
        func.coalesce(func.sum(Invoice.amount), 0),
        func.coalesce(func.sum(case((Invoice.status == "Pending", Invoice.amount - Invoice.paid_amount), else_=0)), 0),
        func.sum(case((Invoice.status == "Paid", 1), else_=0)),
        func.coalesce(func.sum(Invoice.amount - Invoice.paid_amount), 0),
    ).one()
    financial = {
        "total_revenue": float(invoice_totals[0] or 0),
        "pending_payments": float(invoice_totals[1] or 0),
        "paid_invoices": invoice_totals[2] or 0,
        "outstanding_amount": float(invoice_totals[3] or 0),
    }

    task_query = db.query(SalesTask)
    if exhibition and exhibition != "all":
        task_query = task_query.filter(SalesTask.exhibition == exhibition)
    day_start = datetime.combine(today, time.min)
    day_end = day_start + timedelta(days=1)
    tasks = {
        "todays_followups": task_query.filter(SalesTask.task_type == "Follow-up", SalesTask.due_at >= day_start, SalesTask.due_at < day_end).count(),
        "meetings": task_query.filter(SalesTask.task_type == "Meeting", SalesTask.due_at >= day_start, SalesTask.due_at < day_end).count(),
        "pending_tasks": task_query.filter(SalesTask.status == "Pending").count(),
        "overdue_tasks": task_query.filter(SalesTask.status == "Pending", SalesTask.due_at < datetime.now()).count(),
    }

    lead_year = func.extract("year", Lead.created_at)
    lead_month = func.extract("month", Lead.created_at)
    monthly_sales_rows = lead_query.filter(Lead.status.in_(CONVERTED_LEAD_STATUSES)).with_entities(
        lead_year, lead_month, func.count(Lead.id)
    ).group_by(lead_year, lead_month).order_by(lead_year, lead_month).all()
    invoice_year = func.extract("year", Invoice.issued_at)
    invoice_month = func.extract("month", Invoice.issued_at)
    revenue_rows = invoice_query.with_entities(
        invoice_year, invoice_month, func.coalesce(func.sum(Invoice.paid_amount), 0)
    ).group_by(invoice_year, invoice_month).order_by(invoice_year, invoice_month).all()
    funnel_order = ["New", "Active", "Converted", "Lost"]
    raw_funnel_counts = {row[0]: row[1] for row in lead_query.with_entities(Lead.status, func.count(Lead.id)).group_by(Lead.status).all()}
    funnel_counts = {
        "New": raw_funnel_counts.get("New", 0),
        "Active": sum(raw_funnel_counts.get(item, 0) for item in ACTIVE_LEAD_STATUSES),
        "Converted": sum(raw_funnel_counts.get(item, 0) for item in CONVERTED_LEAD_STATUSES),
        "Lost": raw_funnel_counts.get("Lost", 0),
    }
    executive_lead_conditions = [Lead.assigned_to == User.id]
    if start_date:
        executive_lead_conditions.append(Lead.created_at >= datetime.combine(start_date, time.min))
    if end_date:
        executive_lead_conditions.append(Lead.created_at < datetime.combine(end_date + timedelta(days=1), time.min))
    if exhibition and exhibition != "all":
        executive_lead_conditions.append(Lead.exhibition == exhibition)
    executive_rows = db.query(User).join(Role, User.role_id == Role.id).outerjoin(
        Lead, and_(*executive_lead_conditions)
    ).filter(Role.name == "Sales Executive").with_entities(
        User.name, func.count(Lead.id), func.sum(case((Lead.status.in_(CONVERTED_LEAD_STATUSES), 1), else_=0))
    ).group_by(User.id, User.name).order_by(func.count(Lead.id).desc(), User.name).all()
    exhibition_revenue_rows = invoice_query.with_entities(
        Invoice.exhibition, func.coalesce(func.sum(Invoice.paid_amount), 0)
    ).group_by(Invoice.exhibition).order_by(func.sum(Invoice.paid_amount).desc()).all()
    payment_rows = invoice_query.with_entities(
        Invoice.status, func.coalesce(func.sum(Invoice.amount), 0)
    ).group_by(Invoice.status).all()

    exhibition_names = {value for (value,) in db.query(Lead.exhibition).distinct().all() if value}
    exhibition_names.update(value for (value,) in db.query(Exhibition.name).distinct().all() if value)
    exhibition_names.update(value for (value,) in db.query(Invoice.exhibition).distinct().all() if value)

    return DashboardResponse(
        sales=sales,
        customers=customers,
        exhibitions_summary=exhibitions_summary,
        financial=financial,
        tasks=tasks,
        charts={
            "monthly_sales": [{"label": f"{int(year):04d}-{int(month):02d}", "value": count} for year, month, count in monthly_sales_rows],
            "revenue_trend": [{"label": f"{int(year):04d}-{int(month):02d}", "value": float(value)} for year, month, value in revenue_rows],
            "lead_conversion_funnel": [{"label": label, "value": funnel_counts.get(label, 0)} for label in funnel_order],
            "executive_performance": [{"label": name, "value": total, "converted": converted or 0} for name, total, converted in executive_rows],
            "exhibition_revenue": [{"label": label or "Unassigned", "value": float(value)} for label, value in exhibition_revenue_rows],
            "payment_status": [{"label": label, "value": float(value)} for label, value in payment_rows],
        },
        exhibitions=sorted(exhibition_names),
        refreshed_at=datetime.utcnow(),
    )
