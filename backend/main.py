from pathlib import Path

from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from app.database import Base, apply_compatibility_migrations, engine, SessionLocal
from app.models import Role, User
from app.utils import hash_password
from app.routers import admin, auth, dashboard, leads
from app.dependencies import require_role

# Create database tables
Base.metadata.create_all(bind=engine)
apply_compatibility_migrations()

app = FastAPI(title="RBAC Auth System")
uploads_directory = Path(__file__).resolve().parent / "uploads"
uploads_directory.mkdir(exist_ok=True)
app.mount("/uploads", StaticFiles(directory=uploads_directory), name="uploads")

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

# Sample protected endpoints
@app.get("/api/finance/reports", dependencies=[Depends(require_role(["Admin", "Finance"]))])
def get_finance_reports():
    return {"data": "Confidential Finance Data"}

@app.get("/api/admin/dashboard", dependencies=[Depends(require_role(["Admin"]))])
def get_admin_dashboard():
    return {"data": "System Settings"}
