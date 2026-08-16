from pathlib import Path
from threading import Event, Thread

from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from app.database import Base, apply_compatibility_migrations, engine, SessionLocal
from app.models import Role, User
from app.utils import hash_password
from app.routers import admin, auth, booths, clients, communications, dashboard, documents, exhibitions, invoices, leads, notifications, quotations, reports, tasks
from app.dependencies import require_role

reservation_expiry_stop = Event()

# Create database tables
Base.metadata.create_all(bind=engine)
apply_compatibility_migrations()

app = FastAPI(title="RBAC Auth System")
uploads_directory = Path(__file__).resolve().parent / "uploads"
uploads_directory.mkdir(exist_ok=True)
app.mount("/uploads", StaticFiles(directory=uploads_directory), name="uploads")
client_uploads_directory = Path(__file__).resolve().parent / "client_uploads"
client_uploads_directory.mkdir(exist_ok=True)
app.mount("/client-files", StaticFiles(directory=client_uploads_directory), name="client-files")

# Configure CORS for React integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(dashboard.router)
app.include_router(leads.router)
app.include_router(clients.router)
app.include_router(exhibitions.router)
app.include_router(booths.router)
app.include_router(quotations.router)
app.include_router(quotations.public_router)
app.include_router(invoices.router)
app.include_router(tasks.router)
app.include_router(documents.router)
app.include_router(notifications.router)
app.include_router(communications.router)
app.include_router(communications.public_router)
app.include_router(reports.router)

# Seed initial roles and test users automatically
@app.on_event("startup")
def seed_db():
    db = SessionLocal()
    try:
        if not db.query(Role).first():
            admin_role = Role(name="Administrator", permissions="all")
            sales_manager_role = Role(name="Sales Manager", permissions="read,write")
            sales_executive_role = Role(name="Sales Executive", permissions="read,write", parent_role=sales_manager_role)
            finance_role = Role(name="Finance Team", permissions="read,write")
            design_role = Role(name="Design Team", permissions="read,write")
            
            db.add_all([admin_role, sales_manager_role, sales_executive_role, finance_role, design_role])
            db.commit()

            admin_user = User(
                name="Admin User",
                email="admin@example.com",
                password_hash=hash_password("admin123"),
                department="Management",
                role_id=admin_role.id
            )
            db.add(admin_user)
            db.commit()
    finally:
        db.close()


def reservation_expiry_loop():
    while not reservation_expiry_stop.wait(60):
        db = SessionLocal()
        try:
            booths.expire_reservations(db)
            invoices.sync_overdue(db)
            notifications.process_scheduled_notifications(db)
            communications.process_communication_queue(db)
            reports.process_scheduled_reports(db)
        finally:
            db.close()


@app.on_event("startup")
def start_reservation_expiry_worker():
    db = SessionLocal()
    try:
        booths.normalize_booking_timestamps(db)
    finally:
        db.close()
    reservation_expiry_stop.clear()
    Thread(target=reservation_expiry_loop, name="booth-reservation-expiry", daemon=True).start()


@app.on_event("shutdown")
def stop_reservation_expiry_worker():
    reservation_expiry_stop.set()

# Sample protected endpoints
@app.get("/api/finance/reports", dependencies=[Depends(require_role(["Admin", "Finance"]))])
def get_finance_reports():
    return {"data": "Confidential Finance Data"}

@app.get("/api/admin/dashboard", dependencies=[Depends(require_role(["Admin"]))])
def get_admin_dashboard():
    return {"data": "System Settings"}
