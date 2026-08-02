"""Idempotently populate Module 2 dashboard demo data."""
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from app.database import Base, SessionLocal, engine
from app.models import Client, Exhibition, Invoice, Lead, Role, SalesTask, User


def seed():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        executive = db.query(User).join(Role).filter(Role.name == "Sales Executive").order_by(User.id).first()
        if not executive:
            raise RuntimeError("Create at least one Sales Executive before seeding dashboard data")

        # Demo leads should belong to executives, not managers, for team performance reporting.
        manager_ids = [value for (value,) in db.query(User.id).join(Role).filter(Role.name == "Sales Manager").all()]
        if manager_ids:
            db.query(Lead).filter(Lead.assigned_to.in_(manager_ids)).update(
                {Lead.assigned_to: executive.id}, synchronize_session=False
            )

        today = date.today()
        exhibitions = [
            ("Design Week 2026", today - timedelta(days=75), today - timedelta(days=70), "San Francisco"),
            ("Spring Expo 2026", today - timedelta(days=28), today - timedelta(days=24), "New York"),
            ("Tech Connect 2026", today - timedelta(days=1), today + timedelta(days=3), "Austin"),
            ("Future Commerce 2026", today + timedelta(days=35), today + timedelta(days=38), "Chicago"),
        ]
        for name, start, end, location in exhibitions:
            item = db.query(Exhibition).filter(Exhibition.name == name).first()
            if item:
                item.start_date, item.end_date, item.location = start, end, location
            else:
                db.add(Exhibition(name=name, start_date=start, end_date=end, location=location))

        converted = db.query(Lead).filter(Lead.status == "Converted").order_by(Lead.id).all()
        client_specs = [
            ("Sterling Finance", True, "Tech Connect 2026"),
            ("Willow Hospitality", False, "Spring Expo 2026"),
            ("Cobalt Manufacturing", True, "Tech Connect 2026"),
            ("Aurora Events", False, "Design Week 2026"),
            ("Horizon Analytics", True, "Tech Connect 2026"),
            ("Oakline Properties", False, "Spring Expo 2026"),
            ("Pulse Digital", True, "Design Week 2026"),
        ]
        clients = []
        for index, (company, repeat, exhibition) in enumerate(client_specs):
            lead = converted[index] if index < len(converted) else None
            email = lead.email if lead else f"accounts@{company.lower().replace(' ', '')}.example"
            client = db.query(Client).filter(Client.company_name == company).first()
            if not client:
                client = Client(company_name=company, contact_person=lead.contact_person if lead else None, email=email)
                db.add(client)
            client.status = "Active" if index != 5 else "Inactive"
            client.is_repeat_customer = repeat
            client.exhibition = exhibition
            client.assigned_to = executive.id
            client.converted_from_lead_id = lead.id if lead else None
            client.created_at = datetime.combine(today - timedelta(days=55 - index * 7), time(hour=10))
            clients.append(client)
        db.flush()

        invoice_specs = [
            ("INV-2026-001", 18000, 18000, "Paid", "Design Week 2026", 70),
            ("INV-2026-002", 24500, 24500, "Paid", "Spring Expo 2026", 48),
            ("INV-2026-003", 32000, 32000, "Paid", "Tech Connect 2026", 26),
            ("INV-2026-004", 15500, 5000, "Pending", "Tech Connect 2026", 15),
            ("INV-2026-005", 12000, 2000, "Overdue", "Spring Expo 2026", 42),
            ("INV-2026-006", 28000, 12000, "Pending", "Future Commerce 2026", 5),
            ("INV-2026-007", 21000, 21000, "Paid", "Tech Connect 2026", 3),
            ("INV-2026-008", 9500, 0, "Overdue", "Design Week 2026", 62),
        ]
        for index, (number, amount, paid, status, exhibition, days_ago) in enumerate(invoice_specs):
            invoice = db.query(Invoice).filter(Invoice.invoice_number == number).first()
            if not invoice:
                invoice = Invoice(invoice_number=number)
                db.add(invoice)
            invoice.client_id = clients[index % len(clients)].id
            invoice.exhibition = exhibition
            invoice.amount = Decimal(amount)
            invoice.paid_amount = Decimal(paid)
            invoice.status = status
            invoice.issued_at = datetime.combine(today - timedelta(days=days_ago), time(hour=9))
            invoice.due_at = invoice.issued_at + timedelta(days=30)

        task_specs = [
            ("Follow up with Northstar Retail", "Follow-up", "Pending", 10, "Tech Connect 2026"),
            ("Qualification call with Orbit Media", "Follow-up", "Pending", 15, "Tech Connect 2026"),
            ("Pipeline review", "Meeting", "Pending", 11, "Tech Connect 2026"),
            ("Client proposal meeting", "Meeting", "Pending", 14, "Spring Expo 2026"),
            ("Prepare conversion report", "Task", "Pending", 17, "Tech Connect 2026"),
            ("Send revised quotation", "Task", "Pending", -28, "Spring Expo 2026"),
            ("Confirm exhibition booth", "Task", "Pending", -52, "Future Commerce 2026"),
            ("Archive lost opportunities", "Task", "Completed", -72, "Design Week 2026"),
        ]
        for title, task_type, status, hour_or_minutes, exhibition in task_specs:
            task = db.query(SalesTask).filter(SalesTask.title == title).first()
            if not task:
                task = SalesTask(title=title, assigned_to=executive.id)
                db.add(task)
            task.task_type, task.status, task.exhibition = task_type, status, exhibition
            task.assigned_to = executive.id
            task.due_at = (
                datetime.combine(today, time(hour=hour_or_minutes))
                if hour_or_minutes >= 0
                else datetime.now() + timedelta(minutes=hour_or_minutes)
            )

        db.commit()
        print("Dashboard data seeded successfully.")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    seed()
