from datetime import date, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Client, Invoice, Lead, LeadFollowUp, Role, User
from app.routers import governance


def setup_data():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    executive_role = Role(name="Sales Executive")
    manager_role = Role(name="Sales Manager")
    admin_role = Role(name="Administrator")
    db.add_all([executive_role, manager_role, admin_role]); db.flush()
    first = User(name="Asha", email="asha@example.com", password_hash="x", role=executive_role, department="North")
    second = User(name="Ben", email="ben@example.com", password_hash="x", role=executive_role, department="South")
    manager = User(name="Manager", email="manager@example.com", password_hash="x", role=manager_role)
    admin = User(name="Admin", email="admin@example.com", password_hash="x", role=admin_role)
    db.add_all([first, second, manager, admin]); db.flush()
    leads = [Lead(company_name="Qualified", assigned_to=first.id, status="Brief"),
             Lead(company_name="Converted", assigned_to=first.id, status="Converted"),
             Lead(company_name="Lost", assigned_to=first.id, status="Lost")]
    db.add_all(leads); db.flush()
    client = Client(client_code="CLIENT-1", company_name="Client", assigned_to=first.id)
    db.add(client); db.flush()
    db.add(Invoice(invoice_number="INV-1", client_id=client.id, status="Paid", amount=100,
                   paid_amount=100, issued_at=datetime.now()))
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
