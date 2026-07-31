from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from app.database import Base, apply_compatibility_migrations, engine, SessionLocal
from app.models import Role, User
from app.utils import hash_password
from app.routers import admin, auth
from app.dependencies import require_role

# Create database tables
Base.metadata.create_all(bind=engine)
apply_compatibility_migrations()

app = FastAPI(title="RBAC Auth System")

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

# Seed initial roles and test users automatically
@app.on_event("startup")
def seed_db():
    db = SessionLocal()
    try:
        if not db.query(Role).first():
            admin_role = Role(name="Admin", permissions="all")
            finance_role = Role(name="Finance", permissions="read,write")
            user_role = Role(name="User", permissions="read")
            
            db.add_all([admin_role, finance_role, user_role])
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
