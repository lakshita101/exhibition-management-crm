import datetime
from sqlalchemy import Column, Integer, String, DateTime, Date, ForeignKey, Boolean, Numeric, Text
from sqlalchemy.orm import relationship
from app.database import Base

class Role(Base):
    __tablename__ = "roles"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(50), unique=True, nullable=False)  # e.g., "Admin", "Finance", "User"
    permissions = Column(String(255), nullable=True)
    parent_role_id = Column(Integer, ForeignKey("roles.id"), nullable=True)

    users = relationship("User", back_populates="role")
    parent_role = relationship("Role", remote_side=[id], backref="child_roles")

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    email = Column(String(120), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    department = Column(String(100), nullable=True)
    role_id = Column(Integer, ForeignKey("roles.id"), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    failed_login_attempts = Column(Integer, default=0, nullable=False)
    locked_until = Column(DateTime, nullable=True)
    profile_photo = Column(String(255), nullable=True)

    role = relationship("Role", back_populates="users")

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(120), nullable=False)
    status = Column(String(50), nullable=False)  # "SUCCESS", "FAILED_INVALID_PASSWORD", etc.
    ip_address = Column(String(50), nullable=True)
    timestamp = Column(DateTime, default=datetime.datetime.utcnow)

class Lead(Base):
    __tablename__ = "leads"

    id = Column(Integer, primary_key=True, index=True)
    lead_code = Column(String(30), unique=True, nullable=True, index=True)
    company_name = Column(String(150), nullable=False)
    contact_person = Column(String(100), nullable=True)
    email = Column(String(120), nullable=True)
    phone = Column(String(30), nullable=True)
    country = Column(String(80), nullable=True)
    city = Column(String(80), nullable=True)
    industry = Column(String(100), nullable=True)
    source = Column(String(40), nullable=True)
    priority = Column(String(20), nullable=False, default="Medium")
    expected_revenue = Column(Numeric(12, 2), nullable=False, default=0)
    follow_up_date = Column(DateTime, nullable=True, index=True)
    notes = Column(Text, nullable=True)
    is_archived = Column(Boolean, nullable=False, default=False, index=True)
    archived_at = Column(DateTime, nullable=True)
    status = Column(String(30), nullable=False, default="New")  # New, Contacted, Qualified, Converted, Lost
    exhibition = Column(String(120), nullable=True)
    assigned_to = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    assignee = relationship("User", foreign_keys=[assigned_to])
    creator = relationship("User", foreign_keys=[created_by])


class Client(Base):
    """A customer account used by the Customer Summary dashboard widget."""

    __tablename__ = "clients"

    id = Column(Integer, primary_key=True, index=True)
    company_name = Column(String(150), nullable=False, index=True)
    contact_person = Column(String(100), nullable=True)
    email = Column(String(120), unique=True, index=True, nullable=True)
    phone = Column(String(30), nullable=True)
    status = Column(String(30), nullable=False, default="Active")  # Active, Inactive
    is_repeat_customer = Column(Boolean, nullable=False, default=False)
    exhibition = Column(String(120), nullable=True)
    assigned_to = Column(Integer, ForeignKey("users.id"), nullable=True)
    converted_from_lead_id = Column(Integer, ForeignKey("leads.id"), nullable=True, unique=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)

    assignee = relationship("User")


class LeadActivity(Base):
    __tablename__ = "lead_activities"

    id = Column(Integer, primary_key=True, index=True)
    lead_id = Column(Integer, ForeignKey("leads.id"), nullable=False, index=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    activity_type = Column(String(40), nullable=False)
    description = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)

    lead = relationship("Lead")
    actor = relationship("User")


class LeadFollowUp(Base):
    __tablename__ = "lead_followups"

    id = Column(Integer, primary_key=True, index=True)
    lead_id = Column(Integer, ForeignKey("leads.id"), nullable=False, index=True)
    executive_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    due_at = Column(DateTime, nullable=False, index=True)
    notes = Column(Text, nullable=True)
    outcome = Column(Text, nullable=True)
    is_completed = Column(Boolean, nullable=False, default=False)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    lead = relationship("Lead")
    executive = relationship("User")


class LeadAuditLog(Base):
    __tablename__ = "lead_audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    lead_id = Column(Integer, ForeignKey("leads.id"), nullable=False, index=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    action = Column(String(50), nullable=False)
    changes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)


class LeadAttachment(Base):
    __tablename__ = "lead_attachments"

    id = Column(Integer, primary_key=True, index=True)
    lead_id = Column(Integer, ForeignKey("leads.id"), nullable=False, index=True)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    original_name = Column(String(255), nullable=False)
    stored_name = Column(String(255), unique=True, nullable=False)
    content_type = Column(String(120), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    converted_from_lead = relationship("Lead")


class Exhibition(Base):
    __tablename__ = "exhibitions"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), unique=True, nullable=False, index=True)
    start_date = Column(Date, nullable=False, index=True)
    end_date = Column(Date, nullable=False, index=True)
    location = Column(String(180), nullable=True)


class Invoice(Base):
    __tablename__ = "invoices"

    id = Column(Integer, primary_key=True, index=True)
    invoice_number = Column(String(60), unique=True, nullable=False, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True)
    exhibition = Column(String(120), nullable=True, index=True)
    amount = Column(Numeric(12, 2), nullable=False, default=0)
    paid_amount = Column(Numeric(12, 2), nullable=False, default=0)
    status = Column(String(30), nullable=False, default="Pending")  # Pending, Paid, Overdue
    issued_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    due_at = Column(DateTime, nullable=True)

    client = relationship("Client")


class SalesTask(Base):
    __tablename__ = "sales_tasks"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(180), nullable=False)
    task_type = Column(String(30), nullable=False, default="Task")  # Follow-up, Meeting, Task
    status = Column(String(30), nullable=False, default="Pending")  # Pending, Completed
    due_at = Column(DateTime, nullable=False, index=True)
    exhibition = Column(String(120), nullable=True, index=True)
    assigned_to = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    assignee = relationship("User")
