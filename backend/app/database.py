import os
import re
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker, declarative_base
from dotenv import load_dotenv
from app.config import data_path

load_dotenv()

# Fallback to SQLite if DATABASE_URL isn't specified in .env
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{data_path('auth_app.db')}")

# connect_args is needed only for SQLite
if DATABASE_URL.startswith("sqlite"):
    engine_kwargs = {"connect_args": {"check_same_thread": False}}
else:
    engine_kwargs = {
        "pool_pre_ping": True,
        "pool_size": int(os.getenv("DB_POOL_SIZE", "10")),
        "max_overflow": int(os.getenv("DB_MAX_OVERFLOW", "20")),
        "pool_timeout": int(os.getenv("DB_POOL_TIMEOUT_SECONDS", "30")),
        "pool_recycle": int(os.getenv("DB_POOL_RECYCLE_SECONDS", "1800")),
    }
engine = create_engine(DATABASE_URL, **engine_kwargs)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def _relax_legacy_design_request_links():
    """Allow lead-originated design requests that are not tied to a booth booking."""
    if not DATABASE_URL.startswith("sqlite"):
        return
    inspector = inspect(engine)
    if "design_requests" not in inspector.get_table_names():
        return
    columns = {column["name"]: column for column in inspector.get_columns("design_requests")}
    targets = ("exhibition_id", "booth_id", "booking_id")
    if all(columns.get(name, {}).get("nullable", True) for name in targets):
        return
    with engine.connect() as connection:
        create_sql = connection.execute(text("SELECT sql FROM sqlite_master WHERE type='table' AND name='design_requests'")) .scalar()
        connection.commit()
        if not create_sql:
            return
        for name in targets:
            create_sql = re.sub(rf"(\b{name}\b\s+INTEGER)\s+NOT NULL", r"\1", create_sql, flags=re.IGNORECASE)
        names = [column["name"] for column in inspector.get_columns("design_requests")]
        quoted = ", ".join(f'"{name}"' for name in names)
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.exec_driver_sql("PRAGMA legacy_alter_table=ON")
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            connection.exec_driver_sql("ALTER TABLE design_requests RENAME TO design_requests_legacy")
            connection.exec_driver_sql(create_sql)
            connection.exec_driver_sql(f"INSERT INTO design_requests ({quoted}) SELECT {quoted} FROM design_requests_legacy")
            connection.exec_driver_sql("DROP TABLE design_requests_legacy")
            connection.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS ix_design_requests_request_code ON design_requests (request_code)")
            for name in ("client_id", "exhibition_id", "booth_id", "booking_id", "sales_executive_id", "assigned_designer_id", "status", "current_stage"):
                connection.exec_driver_sql(f"CREATE INDEX IF NOT EXISTS ix_design_requests_{name} ON design_requests ({name})")
            connection.exec_driver_sql("COMMIT")
        except Exception:
            connection.exec_driver_sql("ROLLBACK")
            raise
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def apply_compatibility_migrations():
    """Apply the small schema update required by existing SQLite demo databases."""
    if not DATABASE_URL.startswith("sqlite"):
        return

    _relax_legacy_design_request_links()
    inspector = inspect(engine)
    table_names = inspector.get_table_names()
    if "users" not in table_names:
        return

    columns = {column["name"] for column in inspector.get_columns("users")}
    role_columns = {column["name"] for column in inspector.get_columns("roles")} if "roles" in table_names else set()
    with engine.begin() as connection:
        if "is_active" not in columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1"))
        if "failed_login_attempts" not in columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN failed_login_attempts INTEGER NOT NULL DEFAULT 0"))
        if "locked_until" not in columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN locked_until DATETIME"))
        if "profile_photo" not in columns:
            connection.execute(text("ALTER TABLE users ADD COLUMN profile_photo VARCHAR(255)"))
        if role_columns and "parent_role_id" not in role_columns:
            connection.execute(text("ALTER TABLE roles ADD COLUMN parent_role_id INTEGER"))
        if role_columns:
            connection.execute(text("""
                UPDATE roles
                SET parent_role_id = (SELECT id FROM roles WHERE name = 'Sales Manager')
                WHERE name = 'Sales Executive' AND parent_role_id IS NULL
            """))
        lead_columns = {column["name"] for column in inspector.get_columns("leads")} if "leads" in table_names else set()
        if lead_columns and "exhibition" not in lead_columns:
            connection.execute(text("ALTER TABLE leads ADD COLUMN exhibition VARCHAR(120)"))
        lead_additions = {
            "lead_code": "VARCHAR(30)", "country": "VARCHAR(80)", "city": "VARCHAR(80)",
            "industry": "VARCHAR(100)", "source": "VARCHAR(40)",
            "priority": "VARCHAR(20) NOT NULL DEFAULT 'Medium'",
            "expected_revenue": "NUMERIC(12, 2) NOT NULL DEFAULT 0",
            "follow_up_date": "DATETIME", "notes": "TEXT",
            "is_archived": "BOOLEAN NOT NULL DEFAULT 0", "archived_at": "DATETIME", "created_by": "INTEGER",
            "brief_json": "TEXT", "brief_attachment_id": "INTEGER",
        }
        for column_name, definition in lead_additions.items():
            if lead_columns and column_name not in lead_columns:
                connection.execute(text(f"ALTER TABLE leads ADD COLUMN {column_name} {definition}"))
        attachment_columns = {column["name"] for column in inspector.get_columns("lead_attachments")} if "lead_attachments" in table_names else set()
        if attachment_columns and "category" not in attachment_columns:
            connection.execute(text("ALTER TABLE lead_attachments ADD COLUMN category VARCHAR(40) NOT NULL DEFAULT 'Lead Document'"))
        if lead_columns:
            connection.execute(text("UPDATE leads SET status = 'Meeting Scheduled' WHERE status = 'Proposal Sent'"))
            connection.execute(text("""
                UPDATE leads
                SET exhibition = CASE
                    WHEN id <= 10 THEN 'Spring Expo 2026'
                    WHEN id <= 20 THEN 'Tech Connect 2026'
                    ELSE 'Design Week 2026'
                END
                WHERE exhibition IS NULL
            """))
            connection.execute(text("UPDATE leads SET lead_code = printf('LEAD-%06d', id) WHERE lead_code IS NULL"))
            connection.execute(text("UPDATE leads SET created_by = assigned_to WHERE created_by IS NULL"))
            connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_leads_lead_code ON leads (lead_code)"))
        client_columns = {column["name"] for column in inspector.get_columns("clients")} if "clients" in table_names else set()
        client_additions = {
            "client_code": "VARCHAR(30)", "company_logo": "VARCHAR(255)",
            "client_type": "VARCHAR(30) NOT NULL DEFAULT 'Design Client'",
            "workflow_stage": "VARCHAR(50) NOT NULL DEFAULT 'Active'",
            "gst_vat_number": "VARCHAR(60)", "website": "VARCHAR(255)",
            "industry": "VARCHAR(100)", "address": "TEXT", "country": "VARCHAR(80)",
            "state": "VARCHAR(80)", "city": "VARCHAR(80)", "pin_code": "VARCHAR(20)",
            "billing_address": "TEXT", "shipping_address": "TEXT",
            "secondary_contact": "VARCHAR(100)", "landline": "VARCHAR(30)",
            "account_manager_name": "VARCHAR(100)",
            "is_archived": "BOOLEAN NOT NULL DEFAULT 0", "archived_at": "DATETIME",
        }
        for column_name, definition in client_additions.items():
            if client_columns and column_name not in client_columns:
                connection.execute(text(f"ALTER TABLE clients ADD COLUMN {column_name} {definition}"))
        if client_columns:
            connection.execute(text("UPDATE clients SET client_code = printf('CLIENT-%06d', id) WHERE client_code IS NULL"))
            connection.execute(text("UPDATE clients SET client_type = 'Design Client' WHERE client_type IS NULL OR trim(client_type) = ''"))
            if "booth_bookings" in table_names:
                connection.execute(text("UPDATE clients SET client_type = 'Booth Client', workflow_stage = COALESCE(workflow_stage, 'Booth Client Created') WHERE id IN (SELECT DISTINCT client_id FROM booth_bookings)"))
            connection.execute(text("UPDATE clients SET workflow_stage = 'Active' WHERE workflow_stage IS NULL OR trim(workflow_stage) = ''"))
            connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_clients_client_code ON clients (client_code)"))
        exhibition_columns = {column["name"] for column in inspector.get_columns("exhibitions")} if "exhibitions" in table_names else set()
        exhibition_additions = {
            "exhibition_code": "VARCHAR(30)", "industry": "VARCHAR(100)",
            "organizer": "VARCHAR(150)", "venue": "VARCHAR(180)", "city": "VARCHAR(80)",
            "state": "VARCHAR(80)", "country": "VARCHAR(80)", "hall_number": "VARCHAR(50)",
            "registration_deadline": "DATE", "status": "VARCHAR(30) NOT NULL DEFAULT 'Upcoming'",
            "description": "TEXT", "is_archived": "BOOLEAN NOT NULL DEFAULT 0",
            "archived_at": "DATETIME", "created_by": "INTEGER", "created_at": "DATETIME",
            "updated_at": "DATETIME",
        }
        for column_name, definition in exhibition_additions.items():
            if exhibition_columns and column_name not in exhibition_columns:
                connection.execute(text(f"ALTER TABLE exhibitions ADD COLUMN {column_name} {definition}"))
        if exhibition_columns:
            connection.execute(text("UPDATE exhibitions SET exhibition_code = printf('EXH-%06d', id) WHERE exhibition_code IS NULL"))
            connection.execute(text("UPDATE exhibitions SET created_at = CURRENT_TIMESTAMP WHERE created_at IS NULL"))
            connection.execute(text("UPDATE exhibitions SET updated_at = CURRENT_TIMESTAMP WHERE updated_at IS NULL"))
            connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_exhibitions_exhibition_code ON exhibitions (exhibition_code)"))
        booth_columns = {column["name"] for column in inspector.get_columns("booths")} if "booths" in table_names else set()
        if booth_columns:
            # Preserve every existing record while making conflicting booth numbers
            # visibly unique before enforcing the SRS constraint.
            connection.execute(text("UPDATE booths SET booth_number = trim(booth_number)"))
            connection.execute(text("""
                UPDATE booths
                SET booth_number = booth_number || '-DUP-' || id
                WHERE id IN (
                    SELECT duplicate.id
                    FROM booths AS duplicate
                    WHERE EXISTS (
                        SELECT 1 FROM booths AS original
                        WHERE original.exhibition_id = duplicate.exhibition_id
                          AND lower(trim(original.booth_number)) = lower(trim(duplicate.booth_number))
                          AND original.id < duplicate.id
                    )
                )
            """))
            connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_booth_exhibition_number ON booths (exhibition_id, booth_number COLLATE NOCASE)"))
            connection.execute(text("""
                UPDATE booths
                SET gst_amount = ROUND(total_price * gst_rate / 100.0, 2),
                    final_price = ROUND(total_price + (total_price * gst_rate / 100.0) - discount, 2)
            """))
        quotation_columns = {column["name"] for column in inspector.get_columns("client_quotations")} if "client_quotations" in table_names else set()
        if quotation_columns and "booth_booking_id" not in quotation_columns:
            connection.execute(text("ALTER TABLE client_quotations ADD COLUMN booth_booking_id INTEGER"))
            connection.execute(text("CREATE INDEX IF NOT EXISTS ix_client_quotations_booth_booking_id ON client_quotations (booth_booking_id)"))
        quotation_additions = {
            "exhibition_id": "INTEGER", "booth_id": "INTEGER", "sales_executive_id": "INTEGER",
            "design_request_id": "INTEGER",
            "issue_date": "DATE", "expiry_date": "DATE", "currency": "VARCHAR(10) NOT NULL DEFAULT 'INR'",
            "subtotal": "NUMERIC(12, 2) NOT NULL DEFAULT 0", "gst_rate": "NUMERIC(5, 2) NOT NULL DEFAULT 18",
            "gst_amount": "NUMERIC(12, 2) NOT NULL DEFAULT 0", "discount": "NUMERIC(12, 2) NOT NULL DEFAULT 0",
            "notes": "TEXT", "booth_details": "TEXT", "manpower_details": "TEXT", "transportation_details": "TEXT",
            "revision_number": "INTEGER NOT NULL DEFAULT 1", "approved_by": "INTEGER",
            "approved_at": "DATETIME", "sent_at": "DATETIME", "accepted_at": "DATETIME",
            "rejected_at": "DATETIME", "converted_at": "DATETIME",
        }
        for column_name, definition in quotation_additions.items():
            if quotation_columns and column_name not in quotation_columns:
                connection.execute(text(f"ALTER TABLE client_quotations ADD COLUMN {column_name} {definition}"))
        design_columns = {column["name"] for column in inspector.get_columns("design_requests")} if "design_requests" in table_names else set()
        if design_columns and "lead_id" not in design_columns:
            connection.execute(text("ALTER TABLE design_requests ADD COLUMN lead_id INTEGER"))
            connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_design_requests_lead_id ON design_requests (lead_id)"))
        version_columns = {column["name"] for column in inspector.get_columns("design_versions")} if "design_versions" in table_names else set()
        if version_columns and "extra_document_ids" not in version_columns:
            connection.execute(text("ALTER TABLE design_versions ADD COLUMN extra_document_ids TEXT"))
        design_task_columns = {column["name"] for column in inspector.get_columns("design_tasks")} if "design_tasks" in table_names else set()
        design_task_additions = {
            "submitted_at": "DATETIME", "reviewed_at": "DATETIME", "reviewed_by": "INTEGER",
            "review_feedback": "TEXT",
        }
        for column_name, definition in design_task_additions.items():
            if design_task_columns and column_name not in design_task_columns:
                connection.execute(text(f"ALTER TABLE design_tasks ADD COLUMN {column_name} {definition}"))
        invoice_columns = {column["name"] for column in inspector.get_columns("invoices")} if "invoices" in table_names else set()
        if invoice_columns and "booth_booking_id" not in invoice_columns:
            connection.execute(text("ALTER TABLE invoices ADD COLUMN booth_booking_id INTEGER"))
            connection.execute(text("CREATE INDEX IF NOT EXISTS ix_invoices_booth_booking_id ON invoices (booth_booking_id)"))
        invoice_additions = {
            "quotation_id": "INTEGER", "invoice_date": "DATE", "due_date": "DATE",
            "currency": "VARCHAR(10) NOT NULL DEFAULT 'INR'", "subtotal": "NUMERIC(12, 2) NOT NULL DEFAULT 0",
            "gst_rate": "NUMERIC(5, 2) NOT NULL DEFAULT 18", "gst_amount": "NUMERIC(12, 2) NOT NULL DEFAULT 0",
            "discount": "NUMERIC(12, 2) NOT NULL DEFAULT 0", "balance_due": "NUMERIC(12, 2) NOT NULL DEFAULT 0",
            "payment_terms": "TEXT", "generated_at": "DATETIME", "sent_at": "DATETIME", "cancelled_at": "DATETIME",
        }
        for column_name, definition in invoice_additions.items():
            if invoice_columns and column_name not in invoice_columns:
                connection.execute(text(f"ALTER TABLE invoices ADD COLUMN {column_name} {definition}"))
        if invoice_columns:
            connection.execute(text("UPDATE invoices SET invoice_date = date(issued_at) WHERE invoice_date IS NULL"))
            connection.execute(text("UPDATE invoices SET due_date = date(due_at) WHERE due_date IS NULL AND due_at IS NOT NULL"))
            connection.execute(text("UPDATE invoices SET subtotal = amount WHERE subtotal = 0"))
            connection.execute(text("UPDATE invoices SET balance_due = MAX(amount - paid_amount, 0) WHERE balance_due = 0"))
            connection.execute(text("UPDATE invoices SET status = CASE WHEN paid_amount >= amount AND amount > 0 THEN 'Paid' WHEN paid_amount > 0 THEN 'Partially Paid' ELSE 'Generated' END WHERE status IN ('Pending', 'Paid')"))
        payment_columns = {column["name"] for column in inspector.get_columns("invoice_payments")} if "invoice_payments" in table_names else set()
        if payment_columns and "status" not in payment_columns:
            connection.execute(text("ALTER TABLE invoice_payments ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'Paid'"))
        task_columns = {column["name"] for column in inspector.get_columns("sales_tasks")} if "sales_tasks" in table_names else set()
        task_additions = {"task_code":"VARCHAR(30)","description":"TEXT","priority":"VARCHAR(20) NOT NULL DEFAULT 'Medium'","start_at":"DATETIME","reminder_at":"DATETIME","reminder_sent_at":"DATETIME","completed_at":"DATETIME","lead_id":"INTEGER","client_id":"INTEGER","exhibition_id":"INTEGER","created_by":"INTEGER","updated_at":"DATETIME"}
        for column_name, definition in task_additions.items():
            if task_columns and column_name not in task_columns: connection.execute(text(f"ALTER TABLE sales_tasks ADD COLUMN {column_name} {definition}"))
        if task_columns:
            connection.execute(text("UPDATE sales_tasks SET task_code = printf('TASK-%06d', id) WHERE task_code IS NULL"))
            connection.execute(text("UPDATE sales_tasks SET created_by = assigned_to WHERE created_by IS NULL"))
            connection.execute(text("UPDATE sales_tasks SET updated_at = created_at WHERE updated_at IS NULL"))
            connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_sales_tasks_task_code ON sales_tasks (task_code)"))
        communication_columns = {column["name"] for column in inspector.get_columns("outbound_communications")} if "outbound_communications" in table_names else set()
        communication_additions = {
            "event_start_at": "DATETIME", "event_end_at": "DATETIME",
        }
        for column_name, definition in communication_additions.items():
            if communication_columns and column_name not in communication_columns:
                connection.execute(text(f"ALTER TABLE outbound_communications ADD COLUMN {column_name} {definition}"))
        report_columns = {column["name"] for column in inspector.get_columns("report_history")} if "report_history" in table_names else set()
        if report_columns and "snapshot_json" not in report_columns:
            connection.execute(text("ALTER TABLE report_history ADD COLUMN snapshot_json TEXT"))
        schedule_columns = {column["name"] for column in inspector.get_columns("scheduled_reports")} if "scheduled_reports" in table_names else set()
        if schedule_columns and "schedule_status" not in schedule_columns:
            connection.execute(text("ALTER TABLE scheduled_reports ADD COLUMN schedule_status VARCHAR(20) NOT NULL DEFAULT 'Active'"))
