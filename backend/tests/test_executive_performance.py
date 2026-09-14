from datetime import date, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import (Booth, BoothCategory, Client, DesignRequest, DesignTask, Exhibition,
                        Invoice, InvoicePayment, Lead, LeadFollowUp, Role, SalesTask, User)
from app.routers import governance


def setup_data():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    executive_role = Role(name="Sales Executive")
    manager_role = Role(name="Sales Manager")
    admin_role = Role(name="Administrator")
    design_role = Role(name="Design Team")
    db.add_all([executive_role, manager_role, admin_role, design_role]); db.flush()
    first = User(name="Asha", email="asha@example.com", password_hash="x", role=executive_role, department="North")
    second = User(name="Ben", email="ben@example.com", password_hash="x", role=executive_role, department="South")
    manager = User(name="Manager", email="manager@example.com", password_hash="x", role=manager_role)
    admin = User(name="Admin", email="admin@example.com", password_hash="x", role=admin_role)
    designer = User(name="Designer", email="designer@example.com", password_hash="x", role=design_role)
    db.add_all([first, second, manager, admin, designer]); db.flush()
    leads = [Lead(company_name="Qualified", assigned_to=first.id, status="Brief"),
             Lead(company_name="Converted", assigned_to=first.id, status="Converted"),
             Lead(company_name="Lost", assigned_to=first.id, status="Lost")]
    db.add_all(leads); db.flush()
    client = Client(client_code="CLIENT-1", company_name="Client", assigned_to=first.id)
    db.add(client); db.flush()
    invoice = Invoice(invoice_number="INV-1", client_id=client.id, status="Paid", amount=100,
                      paid_amount=100, gst_amount=18, issued_at=datetime.now())
    db.add(invoice); db.flush()
    db.add(InvoicePayment(invoice_id=invoice.id, receipt_number="RCT-1", amount=100,
                          payment_method="Bank", status="Paid", received_by=admin.id, received_at=datetime.now()))
    exhibition = Exhibition(name="Expo", start_date=date.today(), end_date=date.today(), status="Ongoing")
    category = BoothCategory(name="Standard")
    db.add_all([exhibition, category]); db.flush()
    db.add(Booth(exhibition_id=exhibition.id, hall_number="1", booth_number="A1", category_id=category.id,
                 area=9, width=3, length=3, price_per_sqm=100, total_price=900, gst_amount=162,
                 final_price=1062, booking_status="Booked", sales_executive_id=first.id))
    request = DesignRequest(client_id=client.id, sales_executive_id=first.id, assigned_designer_id=designer.id,
                            status="Concept Design", current_stage="Concept Design", required_delivery_date=date.today())
    db.add(request); db.flush()
    db.add(DesignTask(design_request_id=request.id, title="Concept", assigned_to=designer.id,
                      deadline=datetime.now(), status="Completed", created_by=designer.id))
    db.add(SalesTask(title="Follow up", due_at=datetime.now(), assigned_to=first.id, status="Completed"))
    db.add_all([LeadFollowUp(lead_id=leads[0].id, executive_id=first.id,
                             due_at=datetime.now() - timedelta(days=1), is_completed=False),
                LeadFollowUp(lead_id=leads[0].id, executive_id=first.id,
                             due_at=datetime.now() + timedelta(days=1), is_completed=False)])
    db.commit()
    return db, first, manager, admin


def breakdowns(user, db, sales_executive_id=None, department=None):
    result = governance.kpis(date_from=date.today().replace(day=1), date_to=date.today(),
                             exhibition_id=None, sales_executive_id=sales_executive_id, client_id=None,
                             country=None, department=department, current_user=user, db=db)
    return result["data"]["breakdowns"]


def test_kpi_breakdowns_are_section_specific_role_scoped_and_use_existing_calculations():
    db, executive, manager, admin = setup_data()
    own_breakdowns = breakdowns(executive, db)
    assert set(own_breakdowns) == {"sales", "leads", "customers", "exhibitions", "operations"}
    own = own_breakdowns["leads"]["rows"]
    assert len(own) == 1
    assert own[0] == {"user_id": executive.id, "name": "Asha", "leads": 3, "qualified": 2,
                      "converted": 1, "lost": 1, "conversion_rate": 33.33}
    assert own_breakdowns["sales"]["rows"][0]["revenue"] == 100.0
    assert own_breakdowns["sales"]["rows"][0]["sales"] == 1
    assert {row["name"] for row in breakdowns(manager, db)["leads"]["rows"]} == {"Asha", "Ben"}
    assert {row["name"] for row in breakdowns(admin, db)["leads"]["rows"]} == {"Asha", "Ben"}
    assert [row["name"] for row in breakdowns(manager, db, sales_executive_id=executive.id)["leads"]["rows"]] == ["Asha"]
    assert [row["name"] for row in breakdowns(admin, db, department="South")["leads"]["rows"]] == ["Ben"]
    db.close()


def test_every_kpi_breakdown_reconciles_to_its_live_card_totals():
    db, _executive, _manager, admin = setup_data()
    data = governance.kpis(date_from=date.today().replace(day=1), date_to=date.today(), exhibition_id=None,
                           sales_executive_id=None, client_id=None, country=None, department=None,
                           current_user=admin, db=db)["data"]
    rows = data["breakdowns"]
    assert sum(row["revenue"] for row in rows["sales"]["rows"]) == data["sales"]["total_revenue"]
    assert sum(row["sales"] for row in rows["sales"]["rows"]) == data["sales"]["period_sales"]
    assert sum(row["leads"] for row in rows["leads"]["rows"]) == data["leads"]["total"]
    assert sum(row["qualified"] for row in rows["leads"]["rows"]) == data["leads"]["qualified"]
    assert sum(row["converted"] for row in rows["leads"]["rows"]) == data["leads"]["converted"]
    assert sum(row["lost"] for row in rows["leads"]["rows"]) == data["leads"]["lost"]
    assert sum(row["customers"] for row in rows["customers"]["rows"]) == data["customers"]["total"]
    assert sum(row["active"] for row in rows["customers"]["rows"]) == data["customers"]["active"]
    assert sum(row["repeat"] for row in rows["customers"]["rows"]) == data["customers"]["repeat"]
    assert len(rows["exhibitions"]["rows"]) == data["exhibitions"]["total"]
    assert sum(row["status"] == "Ongoing" for row in rows["exhibitions"]["rows"]) == data["exhibitions"]["active"]
    assert sum(row["status"] == "Upcoming" for row in rows["exhibitions"]["rows"]) == data["exhibitions"]["upcoming"]
    assert sum(row["booths"] for row in rows["exhibitions"]["rows"]) == data["exhibitions"]["total_booths"]
    assert sum(row["revenue"] for row in rows["exhibitions"]["rows"]) == data["exhibitions"]["booth_revenue"]
    assert sum(row["outstanding"] for row in rows["finance"]["rows"]) == data["finance"]["outstanding_payments"]
    assert sum(row["received"] for row in rows["finance"]["rows"]) == data["finance"]["payments_received"]
    assert sum(row["overdue"] for row in rows["finance"]["rows"]) == data["finance"]["overdue_payments"]
    assert sum(row["gst"] for row in rows["finance"]["rows"]) == data["finance"]["gst_collected"]
    assert sum(row["completed"] for row in rows["operations"]["rows"]) == data["operations"]["completed_tasks"]
    assert sum(row["pending"] for row in rows["operations"]["rows"]) == data["operations"]["pending_tasks"]
    assert sum(row["requests"] for row in rows["design"]["rows"]) == data["design"]["total_requests"]
    assert sum(row["new"] for row in rows["design"]["rows"]) == data["design"]["new_requests"]
    assert sum(row["in_progress"] for row in rows["design"]["rows"]) == data["design"]["in_progress_requests"]
    assert sum(row["review"] for row in rows["design"]["rows"]) == data["design"]["client_review_requests"]
    assert sum(row["revisions"] for row in rows["design"]["rows"]) == data["design"]["revision_requests"]
    assert sum(row["approved"] for row in rows["design"]["rows"]) == data["design"]["approved_requests"]
    assert sum(row["overdue"] for row in rows["design"]["rows"]) == data["design"]["overdue_requests"]
    assert sum(row["due_today"] for row in rows["design"]["rows"]) == data["design"]["due_today_requests"]
    assert sum(row["completed_tasks"] for row in rows["design"]["rows"]) == data["design"]["completed_design_tasks"]
    assert sum(row["pending_tasks"] for row in rows["design"]["rows"]) == data["design"]["pending_design_tasks"]
    db.close()
