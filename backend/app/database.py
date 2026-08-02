import os
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker, declarative_base
from dotenv import load_dotenv

load_dotenv()

# Fallback to SQLite if DATABASE_URL isn't specified in .env
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./auth_app.db")

# connect_args is needed only for SQLite
engine_kwargs = {"connect_args": {"check_same_thread": False}} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, **engine_kwargs)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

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
        }
        for column_name, definition in lead_additions.items():
            if lead_columns and column_name not in lead_columns:
                connection.execute(text(f"ALTER TABLE leads ADD COLUMN {column_name} {definition}"))
        if lead_columns:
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
