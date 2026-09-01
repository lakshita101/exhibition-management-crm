from threading import Event, Thread

from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from app.database import Base, apply_compatibility_migrations, engine, SessionLocal
from app.models import Role, User
from app.utils import hash_password
from app.routers import admin, auth, booths, clients, communications, dashboard, designs, documents, exhibitions, governance, invoices, leads, notifications, quotations, reports, tasks
from app.dependencies import require_role
from app.rbac import seed_rbac
from app.security import SecurityMiddleware
from app.config import (cors_allowed_origins, data_path, initial_admin_password,
                        use_startup_schema_compatibility, validate_deployment_configuration)

reservation_expiry_stop = Event()

validate_deployment_configuration()
# Local/demo databases retain the established automatic bootstrap behavior.
# Staging and production schemas are advanced explicitly with Alembic.
if use_startup_schema_compatibility():
    Base.metadata.create_all(bind=engine)
    apply_compatibility_migrations()

app = FastAPI(title="Globesctive CRM API", version="4.0")
app.add_middleware(SecurityMiddleware)
uploads_directory = data_path("uploads")
uploads_directory.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=uploads_directory), name="uploads")
branding_uploads_directory = data_path("branding_uploads")
branding_uploads_directory.mkdir(parents=True, exist_ok=True)
app.mount("/branding-files", StaticFiles(directory=branding_uploads_directory), name="branding-files")
client_uploads_directory = data_path("client_uploads")
client_uploads_directory.mkdir(parents=True, exist_ok=True)
app.mount("/client-files", StaticFiles(directory=client_uploads_directory), name="client-files")

# Configure CORS for React integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_allowed_origins(),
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
app.include_router(governance.router)
app.include_router(designs.router)
app.include_router(designs.public_router)


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    message = exc.detail.get("message") if isinstance(exc.detail, dict) else str(exc.detail)
    return JSONResponse(status_code=exc.status_code, content={"success": False, "message": message, "detail": exc.detail, "data": None, "error_details": exc.detail})


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    errors = exc.errors()
    for error in errors:
        if error.get("ctx"):
            error["ctx"] = {key: str(value) for key, value in error["ctx"].items()}
    return JSONResponse(status_code=422, content={"success": False, "message": "Validation failed", "detail": errors, "data": None, "error_details": errors})

# Seed initial roles and test users automatically
@app.on_event("startup")
def seed_db():
    db = SessionLocal()
    try:
        seed_rbac(db)
        admin_role = db.query(Role).filter(Role.name == "Administrator").first()
        if not db.query(User).first():
            admin_user = User(
                name="Admin User",
                email="admin@example.com",
                password_hash=hash_password(initial_admin_password()),
                department="Management",
                role_id=admin_role.id
            )
            db.add(admin_user)
            db.commit()
        from app.design_service import reconcile_confirmed_bookings
        reconcile_confirmed_bookings(db)
        from app.document_service import reconcile_uploaded_documents
        reconcile_uploaded_documents(db)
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
            governance.process_automatic_backups(db)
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
