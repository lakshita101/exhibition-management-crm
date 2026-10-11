import datetime
from sqlalchemy import Column, Integer, String, DateTime, Date, ForeignKey, Boolean, Numeric, Text, UniqueConstraint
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
    brief_json = Column(Text, nullable=True)
    brief_attachment_id = Column(Integer, ForeignKey("lead_attachments.id"), nullable=True)
    assigned_to = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

    assignee = relationship("User", foreign_keys=[assigned_to])
    creator = relationship("User", foreign_keys=[created_by])
    brief_attachment = relationship("LeadAttachment", foreign_keys=[brief_attachment_id])


class Client(Base):
    """A customer account used by the Customer Summary dashboard widget."""

    __tablename__ = "clients"

    id = Column(Integer, primary_key=True, index=True)
    client_code = Column(String(30), unique=True, nullable=True, index=True)
    client_type = Column(String(30), nullable=False, default="Design Client", index=True)
    workflow_stage = Column(String(50), nullable=False, default="Active", index=True)
    company_name = Column(String(150), nullable=False, index=True)
    company_logo = Column(String(255), nullable=True)
    gst_vat_number = Column(String(60), nullable=True)
    website = Column(String(255), nullable=True)
    industry = Column(String(100), nullable=True)
    address = Column(Text, nullable=True)
    country = Column(String(80), nullable=True)
    state = Column(String(80), nullable=True)
    city = Column(String(80), nullable=True)
    pin_code = Column(String(20), nullable=True)
    billing_address = Column(Text, nullable=True)
    shipping_address = Column(Text, nullable=True)
    contact_person = Column(String(100), nullable=True)
    secondary_contact = Column(String(100), nullable=True)
    email = Column(String(120), unique=True, index=True, nullable=True)
    phone = Column(String(30), nullable=True)
    landline = Column(String(30), nullable=True)
    account_manager_name = Column(String(100), nullable=True)
    status = Column(String(30), nullable=False, default="Active")  # Active, Inactive
    is_archived = Column(Boolean, nullable=False, default=False, index=True)
    archived_at = Column(DateTime, nullable=True)
    is_repeat_customer = Column(Boolean, nullable=False, default=False)
    exhibition = Column(String(120), nullable=True)
    assigned_to = Column(Integer, ForeignKey("users.id"), nullable=True)
    converted_from_lead_id = Column(Integer, ForeignKey("leads.id"), nullable=True, unique=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)

    assignee = relationship("User")


class ClientContact(Base):
    __tablename__ = "client_contacts"
    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    designation = Column(String(100), nullable=True)
    email = Column(String(120), nullable=True)
    mobile = Column(String(30), nullable=True)
    is_primary = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class ClientExhibition(Base):
    __tablename__ = "client_exhibitions"
    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    exhibition_id = Column(Integer, ForeignKey("exhibitions.id"), nullable=False, index=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class ClientCommunication(Base):
    __tablename__ = "client_communications"
    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    communication_type = Column(String(40), nullable=False)
    summary = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    actor = relationship("User")


class ClientAttachment(Base):
    __tablename__ = "client_attachments"
    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    category = Column(String(30), nullable=False)
    original_name = Column(String(255), nullable=False)
    stored_name = Column(String(255), unique=True, nullable=False)
    content_type = Column(String(120), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class BudgetEstimate(Base):
    __tablename__ = "budget_estimates"
    id = Column(Integer, primary_key=True, index=True)
    estimate_code = Column(String(40), unique=True, nullable=False, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True, index=True)
    exhibition_id = Column(Integer, ForeignKey("exhibitions.id"), nullable=True, index=True)
    event_name = Column(String(160), nullable=False)
    city = Column(String(80), nullable=False)
    venue = Column(String(180), nullable=True)
    stall_size_sqm = Column(Numeric(10, 2), nullable=False)
    open_sides = Column(Integer, nullable=False, default=1)
    stall_type = Column(String(30), nullable=False)
    event_start_date = Column(Date, nullable=True)
    event_end_date = Column(Date, nullable=True)
    installation_deadline = Column(DateTime, nullable=True)
    client_budget = Column(Numeric(14, 2), nullable=True)
    estimated_cost = Column(Numeric(14, 2), nullable=False)
    recommended_selling_price = Column(Numeric(14, 2), nullable=False)
    expected_gross_margin = Column(Numeric(6, 2), nullable=False)
    budget_status = Column(String(40), nullable=False, default="Viable")
    ai_provider = Column(String(30), nullable=True)
    ai_summary = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)
    client = relationship("Client")
    exhibition_record = relationship("Exhibition")
    creator = relationship("User")
    items = relationship("BudgetEstimateItem", cascade="all, delete-orphan")
    attachments = relationship("BudgetEstimateAttachment", cascade="all, delete-orphan")


class BudgetEstimateItem(Base):
    __tablename__ = "budget_estimate_items"
    id = Column(Integer, primary_key=True, index=True)
    estimate_id = Column(Integer, ForeignKey("budget_estimates.id"), nullable=False, index=True)
    category = Column(String(80), nullable=False)
    estimated_cost = Column(Numeric(14, 2), nullable=False)
    notes = Column(Text, nullable=True)


class BudgetEstimateAttachment(Base):
    __tablename__ = "budget_estimate_attachments"
    id = Column(Integer, primary_key=True, index=True)
    estimate_id = Column(Integer, ForeignKey("budget_estimates.id"), nullable=False, index=True)
    category = Column(String(40), nullable=False)
    original_name = Column(String(255), nullable=False)
    stored_name = Column(String(255), nullable=False, unique=True)
    content_type = Column(String(120), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class ClientQuotation(Base):
    __tablename__ = "client_quotations"
    id = Column(Integer, primary_key=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    exhibition_id = Column(Integer, ForeignKey("exhibitions.id"), nullable=True, index=True)
    booth_id = Column(Integer, ForeignKey("booths.id"), nullable=True, index=True)
    design_request_id = Column(Integer, ForeignKey("design_requests.id"), nullable=True, index=True)
    sales_executive_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    quotation_number = Column(String(60), nullable=False, unique=True, index=True)
    amount = Column(Numeric(12, 2), nullable=False, default=0)
    status = Column(String(30), nullable=False, default="Draft")
    booth_booking_id = Column(Integer, ForeignKey("booth_bookings.id"), nullable=True, index=True)
    issue_date = Column(Date, nullable=True)
    expiry_date = Column(Date, nullable=True, index=True)
    currency = Column(String(10), nullable=False, default="INR")
    subtotal = Column(Numeric(12, 2), nullable=False, default=0)
    gst_rate = Column(Numeric(5, 2), nullable=False, default=18)
    gst_amount = Column(Numeric(12, 2), nullable=False, default=0)
    discount = Column(Numeric(12, 2), nullable=False, default=0)
    notes = Column(Text, nullable=True)
    booth_details = Column(Text, nullable=True)
    manpower_details = Column(Text, nullable=True)
    transportation_details = Column(Text, nullable=True)
    revision_number = Column(Integer, nullable=False, default=1)
    approved_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    sent_at = Column(DateTime, nullable=True)
    accepted_at = Column(DateTime, nullable=True)
    rejected_at = Column(DateTime, nullable=True)
    converted_at = Column(DateTime, nullable=True)
    issued_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class QuotationAttachment(Base):
    __tablename__ = "quotation_attachments"
    id = Column(Integer, primary_key=True, index=True)
    quotation_id = Column(Integer, ForeignKey("client_quotations.id"), nullable=False, index=True)
    original_name = Column(String(255), nullable=False)
    stored_name = Column(String(255), nullable=False, unique=True)
    content_type = Column(String(120), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class QuotationLineItem(Base):
    __tablename__ = "quotation_line_items"
    id = Column(Integer, primary_key=True, index=True)
    quotation_id = Column(Integer, ForeignKey("client_quotations.id"), nullable=False, index=True)
    service = Column(String(80), nullable=False)
    description = Column(Text, nullable=True)
    quantity = Column(Numeric(12, 2), nullable=False)
    unit = Column(String(30), nullable=False, default="Unit")
    unit_price = Column(Numeric(12, 2), nullable=False)
    discount = Column(Numeric(12, 2), nullable=False, default=0)
    gst_rate = Column(Numeric(5, 2), nullable=False, default=18)
    tax_amount = Column(Numeric(12, 2), nullable=False, default=0)
    line_total = Column(Numeric(12, 2), nullable=False)


class QuotationRevision(Base):
    __tablename__ = "quotation_revisions"
    id = Column(Integer, primary_key=True, index=True)
    quotation_id = Column(Integer, ForeignKey("client_quotations.id"), nullable=False, index=True)
    revision_number = Column(Integer, nullable=False)
    snapshot = Column(Text, nullable=False)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class QuotationStatusHistory(Base):
    __tablename__ = "quotation_status_history"
    id = Column(Integer, primary_key=True, index=True)
    quotation_id = Column(Integer, ForeignKey("client_quotations.id"), nullable=False, index=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    status = Column(String(30), nullable=False)
    comments = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    actor = relationship("User")


class QuotationDeliveryLog(Base):
    __tablename__ = "quotation_delivery_logs"
    id = Column(Integer, primary_key=True, index=True)
    quotation_id = Column(Integer, ForeignKey("client_quotations.id"), nullable=False, index=True)
    recipient = Column(String(120), nullable=False)
    subject = Column(String(255), nullable=False)
    message = Column(Text, nullable=True)
    delivery_status = Column(String(255), nullable=False)
    sent_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    sent_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class QuotationResponseToken(Base):
    __tablename__ = "quotation_response_tokens"
    id = Column(Integer, primary_key=True, index=True)
    quotation_id = Column(Integer, ForeignKey("client_quotations.id"), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    recipient = Column(String(120), nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    used_at = Column(DateTime, nullable=True)
    decision = Column(String(20), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class DesignReviewToken(Base):
    __tablename__ = "design_review_tokens"
    id = Column(Integer, primary_key=True, index=True)
    design_request_id = Column(Integer, ForeignKey("design_requests.id"), nullable=False, index=True)
    design_version_id = Column(Integer, ForeignKey("design_versions.id"), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    recipient = Column(String(120), nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    used_at = Column(DateTime, nullable=True)
    decision = Column(String(30), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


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
    category = Column(String(40), nullable=False, default="Lead Document")
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    converted_from_lead = relationship("Lead", foreign_keys=[lead_id])


class Exhibition(Base):
    __tablename__ = "exhibitions"

    id = Column(Integer, primary_key=True, index=True)
    exhibition_code = Column(String(30), unique=True, nullable=True, index=True)
    name = Column(String(120), unique=True, nullable=False, index=True)
    industry = Column(String(100), nullable=True)
    organizer = Column(String(150), nullable=True)
    venue = Column(String(180), nullable=True)
    city = Column(String(80), nullable=True)
    state = Column(String(80), nullable=True)
    country = Column(String(80), nullable=True)
    hall_number = Column(String(50), nullable=True)
    start_date = Column(Date, nullable=False, index=True)
    end_date = Column(Date, nullable=False, index=True)
    registration_deadline = Column(Date, nullable=True, index=True)
    status = Column(String(30), nullable=False, default="Upcoming", index=True)
    description = Column(Text, nullable=True)
    is_archived = Column(Boolean, nullable=False, default=False, index=True)
    archived_at = Column(DateTime, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)
    location = Column(String(180), nullable=True)


class ExhibitionAttachment(Base):
    __tablename__ = "exhibition_attachments"
    id = Column(Integer, primary_key=True, index=True)
    exhibition_id = Column(Integer, ForeignKey("exhibitions.id"), nullable=False, index=True)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    category = Column(String(30), nullable=False)
    original_name = Column(String(255), nullable=False)
    stored_name = Column(String(255), unique=True, nullable=False)
    content_type = Column(String(120), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class ExhibitionExhibitor(Base):
    __tablename__ = "exhibition_exhibitors"
    id = Column(Integer, primary_key=True, index=True)
    exhibition_id = Column(Integer, ForeignKey("exhibitions.id"), nullable=False, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True, index=True)
    company_name = Column(String(150), nullable=False)
    contact_person = Column(String(100), nullable=True)
    email = Column(String(120), nullable=True)
    stand_number = Column(String(50), nullable=True)
    status = Column(String(30), nullable=False, default="Active")
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class ExhibitionRegistration(Base):
    __tablename__ = "exhibition_registrations"
    id = Column(Integer, primary_key=True, index=True)
    exhibition_id = Column(Integer, ForeignKey("exhibitions.id"), nullable=False, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True, index=True)
    attendee_name = Column(String(100), nullable=False)
    attendee_email = Column(String(120), nullable=False)
    booking_reference = Column(String(40), unique=True, nullable=True, index=True)
    status = Column(String(30), nullable=False, default="Registered")
    registered_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class BoothCategory(Base):
    __tablename__ = "booth_categories"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(80), unique=True, nullable=False, index=True)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)


class Booth(Base):
    __tablename__ = "booths"
    __table_args__ = (UniqueConstraint("exhibition_id", "booth_number", name="uq_booth_exhibition_number"),)
    id = Column(Integer, primary_key=True, index=True)
    booth_code = Column(String(30), unique=True, nullable=True, index=True)
    exhibition_id = Column(Integer, ForeignKey("exhibitions.id"), nullable=False, index=True)
    hall_number = Column(String(50), nullable=False)
    booth_number = Column(String(50), nullable=False)
    category_id = Column(Integer, ForeignKey("booth_categories.id"), nullable=False)
    area = Column(Numeric(12, 2), nullable=False)
    width = Column(Numeric(12, 2), nullable=False)
    length = Column(Numeric(12, 2), nullable=False)
    price_per_sqm = Column(Numeric(12, 2), nullable=False)
    total_price = Column(Numeric(12, 2), nullable=False)
    gst_rate = Column(Numeric(5, 2), nullable=False, default=18)
    gst_amount = Column(Numeric(12, 2), nullable=False, default=0)
    discount = Column(Numeric(12, 2), nullable=False, default=0)
    final_price = Column(Numeric(12, 2), nullable=False)
    availability_status = Column(String(30), nullable=False, default="Available", index=True)
    booking_status = Column(String(30), nullable=False, default="Available", index=True)
    assigned_client_id = Column(Integer, ForeignKey("clients.id"), nullable=True, index=True)
    sales_executive_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    reservation_expires_at = Column(DateTime, nullable=True, index=True)
    parent_booth_id = Column(Integer, ForeignKey("booths.id"), nullable=True)
    is_published = Column(Boolean, nullable=False, default=True)
    is_archived = Column(Boolean, nullable=False, default=False, index=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)
    exhibition = relationship("Exhibition")
    category = relationship("BoothCategory")
    assigned_client = relationship("Client")
    sales_executive = relationship("User")


class BoothBooking(Base):
    __tablename__ = "booth_bookings"
    id = Column(Integer, primary_key=True, index=True)
    booking_code = Column(String(40), unique=True, nullable=True, index=True)
    booth_id = Column(Integer, ForeignKey("booths.id"), nullable=False, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    sales_executive_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    status = Column(String(30), nullable=False, default="Reserved", index=True)
    reserved_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=True, index=True)
    confirmed_at = Column(DateTime, nullable=True)
    cancelled_at = Column(DateTime, nullable=True)
    total_price = Column(Numeric(12, 2), nullable=False)
    gst_amount = Column(Numeric(12, 2), nullable=False)
    discount = Column(Numeric(12, 2), nullable=False)
    final_price = Column(Numeric(12, 2), nullable=False)
    quotation_id = Column(Integer, ForeignKey("client_quotations.id"), nullable=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id"), nullable=True)
    notes = Column(Text, nullable=True)
    booth = relationship("Booth")
    client = relationship("Client")
    sales_executive = relationship("User")


class BoothAuditLog(Base):
    __tablename__ = "booth_audit_logs"
    id = Column(Integer, primary_key=True, index=True)
    booth_id = Column(Integer, ForeignKey("booths.id"), nullable=False, index=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    action = Column(String(60), nullable=False)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    actor = relationship("User")


class BoothAttachment(Base):
    __tablename__ = "booth_attachments"
    id = Column(Integer, primary_key=True, index=True)
    booth_id = Column(Integer, ForeignKey("booths.id"), nullable=True, index=True)
    exhibition_id = Column(Integer, ForeignKey("exhibitions.id"), nullable=False, index=True)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    category = Column(String(30), nullable=False)
    original_name = Column(String(255), nullable=False)
    stored_name = Column(String(255), unique=True, nullable=False)
    content_type = Column(String(120), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class Invoice(Base):
    __tablename__ = "invoices"

    id = Column(Integer, primary_key=True, index=True)
    invoice_number = Column(String(60), unique=True, nullable=False, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True)
    exhibition = Column(String(120), nullable=True, index=True)
    amount = Column(Numeric(12, 2), nullable=False, default=0)
    paid_amount = Column(Numeric(12, 2), nullable=False, default=0)
    status = Column(String(30), nullable=False, default="Draft")
    issued_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    due_at = Column(DateTime, nullable=True)
    booth_booking_id = Column(Integer, ForeignKey("booth_bookings.id"), nullable=True, index=True)
    quotation_id = Column(Integer, ForeignKey("client_quotations.id"), nullable=True, index=True)
    invoice_date = Column(Date, nullable=True)
    due_date = Column(Date, nullable=True, index=True)
    currency = Column(String(10), nullable=False, default="INR")
    subtotal = Column(Numeric(12, 2), nullable=False, default=0)
    gst_rate = Column(Numeric(5, 2), nullable=False, default=18)
    gst_amount = Column(Numeric(12, 2), nullable=False, default=0)
    discount = Column(Numeric(12, 2), nullable=False, default=0)
    balance_due = Column(Numeric(12, 2), nullable=False, default=0)
    payment_terms = Column(Text, nullable=True)
    generated_at = Column(DateTime, nullable=True)
    sent_at = Column(DateTime, nullable=True)
    cancelled_at = Column(DateTime, nullable=True)

    client = relationship("Client")


class InvoiceLineItem(Base):
    __tablename__ = "invoice_line_items"
    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id"), nullable=False, index=True)
    description = Column(String(255), nullable=False)
    quantity = Column(Numeric(12, 2), nullable=False, default=1)
    unit_price = Column(Numeric(12, 2), nullable=False, default=0)
    gst_rate = Column(Numeric(5, 2), nullable=False, default=18)
    line_total = Column(Numeric(12, 2), nullable=False, default=0)


class InvoicePayment(Base):
    __tablename__ = "invoice_payments"
    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id"), nullable=False, index=True)
    receipt_number = Column(String(60), nullable=False, unique=True, index=True)
    amount = Column(Numeric(12, 2), nullable=False)
    payment_method = Column(String(40), nullable=False)
    status = Column(String(20), nullable=False, default="Paid")
    reference = Column(String(120), nullable=True)
    notes = Column(Text, nullable=True)
    received_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    received_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    receiver = relationship("User")


class InvoiceAuditLog(Base):
    __tablename__ = "invoice_audit_logs"
    id = Column(Integer, primary_key=True, index=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id"), nullable=False, index=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    action = Column(String(60), nullable=False)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    actor = relationship("User")


class SalesTask(Base):
    __tablename__ = "sales_tasks"

    id = Column(Integer, primary_key=True, index=True)
    task_code = Column(String(30), unique=True, nullable=True, index=True)
    title = Column(String(180), nullable=False)
    description = Column(Text, nullable=True)
    task_type = Column(String(30), nullable=False, default="Task")  # Follow-up, Meeting, Task
    priority = Column(String(20), nullable=False, default="Medium", index=True)
    status = Column(String(30), nullable=False, default="Pending")  # Pending, Completed
    start_at = Column(DateTime, nullable=True, index=True)
    due_at = Column(DateTime, nullable=False, index=True)
    reminder_at = Column(DateTime, nullable=True, index=True)
    reminder_sent_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    lead_id = Column(Integer, ForeignKey("leads.id"), nullable=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True, index=True)
    exhibition_id = Column(Integer, ForeignKey("exhibitions.id"), nullable=True, index=True)
    exhibition = Column(String(120), nullable=True, index=True)
    assigned_to = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)

    assignee = relationship("User", foreign_keys=[assigned_to])
    creator = relationship("User", foreign_keys=[created_by])


class TaskAuditLog(Base):
    __tablename__ = "task_audit_logs"
    id = Column(Integer, primary_key=True, index=True)
    task_id = Column(Integer, ForeignKey("sales_tasks.id"), nullable=False, index=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    action = Column(String(60), nullable=False)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    actor = relationship("User")


class BusinessDocument(Base):
    __tablename__ = "business_documents"
    id = Column(Integer, primary_key=True, index=True)
    document_code = Column(String(30), unique=True, nullable=True, index=True)
    name = Column(String(255), nullable=False, index=True)
    document_type = Column(String(50), nullable=False, index=True)
    description = Column(Text, nullable=True)
    tags = Column(String(500), nullable=True)
    related_module = Column(String(40), nullable=True, index=True)
    related_record_id = Column(Integer, nullable=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True, index=True)
    current_version = Column(Integer, nullable=False, default=1)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    is_archived = Column(Boolean, nullable=False, default=False, index=True)
    archived_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)
    uploader = relationship("User")
    client = relationship("Client")


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, ForeignKey("business_documents.id"), nullable=False, index=True)
    version_number = Column(Integer, nullable=False)
    original_name = Column(String(255), nullable=False)
    stored_name = Column(String(255), unique=True, nullable=False)
    content_type = Column(String(120), nullable=False)
    extension = Column(String(12), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    uploader = relationship("User")


class DocumentAuditLog(Base):
    __tablename__ = "document_audit_logs"
    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, ForeignKey("business_documents.id"), nullable=False, index=True)
    actor_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    action = Column(String(60), nullable=False)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    actor = relationship("User")


class Notification(Base):
    __tablename__ = "notifications"
    id = Column(Integer, primary_key=True, index=True)
    notification_code = Column(String(30), unique=True, nullable=True, index=True)
    notification_type = Column(String(50), nullable=False, index=True)
    title = Column(String(180), nullable=False)
    message = Column(Text, nullable=False)
    recipient_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    related_module = Column(String(40), nullable=True)
    related_record_id = Column(Integer, nullable=True)
    action_url = Column(String(500), nullable=True)
    idempotency_key = Column(String(255), unique=True, nullable=True, index=True)
    is_read = Column(Boolean, nullable=False, default=False, index=True)
    read_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    recipient = relationship("User")


class NotificationPreference(Base):
    __tablename__ = "notification_preferences"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, unique=True, index=True)
    in_app_enabled = Column(Boolean, nullable=False, default=True)
    email_enabled = Column(Boolean, nullable=False, default=False)
    sms_enabled = Column(Boolean, nullable=False, default=False)
    enabled_types = Column(Text, nullable=True)
    reminder_lead_minutes = Column(Integer, nullable=False, default=30)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)
    user = relationship("User")


class NotificationDeliveryAttempt(Base):
    __tablename__ = "notification_delivery_attempts"
    id = Column(Integer, primary_key=True, index=True)
    notification_id = Column(Integer, ForeignKey("notifications.id"), nullable=False, index=True)
    channel = Column(String(20), nullable=False)
    status = Column(String(20), nullable=False, index=True)
    error = Column(Text, nullable=True)
    attempted_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    delivered_at = Column(DateTime, nullable=True)


class CommunicationTemplate(Base):
    __tablename__ = "communication_templates"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False, unique=True, index=True)
    channel = Column(String(20), nullable=False, index=True)
    message_type = Column(String(50), nullable=False, index=True)
    subject_template = Column(String(255), nullable=True)
    body_template = Column(Text, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)


class OutboundCommunication(Base):
    __tablename__ = "outbound_communications"
    id = Column(Integer, primary_key=True, index=True)
    communication_code = Column(String(40), unique=True, nullable=True, index=True)
    channel = Column(String(20), nullable=False, index=True)
    message_type = Column(String(50), nullable=False, index=True)
    recipient_name = Column(String(150), nullable=True)
    recipient_address = Column(String(255), nullable=False, index=True)
    subject = Column(String(255), nullable=True)
    body = Column(Text, nullable=False)
    status = Column(String(20), nullable=False, default="Draft", index=True)
    related_module = Column(String(40), nullable=True, index=True)
    related_record_id = Column(Integer, nullable=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=True, index=True)
    document_id = Column(Integer, ForeignKey("business_documents.id"), nullable=True)
    scheduled_at = Column(DateTime, nullable=True, index=True)
    event_start_at = Column(DateTime, nullable=True)
    event_end_at = Column(DateTime, nullable=True)
    queued_at = Column(DateTime, nullable=True)
    sent_at = Column(DateTime, nullable=True)
    delivered_at = Column(DateTime, nullable=True)
    read_at = Column(DateTime, nullable=True)
    failed_at = Column(DateTime, nullable=True)
    provider_message_id = Column(String(255), nullable=True, index=True)
    error = Column(Text, nullable=True)
    retry_count = Column(Integer, nullable=False, default=0)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)
    sender = relationship("User")
    client = relationship("Client")


class CommunicationDeliveryLog(Base):
    __tablename__ = "communication_delivery_logs"
    id = Column(Integer, primary_key=True, index=True)
    communication_id = Column(Integer, ForeignKey("outbound_communications.id"), nullable=False, index=True)
    status = Column(String(20), nullable=False)
    provider_response = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)


class SecureDocumentLink(Base):
    __tablename__ = "secure_document_links"
    id = Column(Integer, primary_key=True, index=True)
    token_hash = Column(String(64), unique=True, nullable=False, index=True)
    document_id = Column(Integer, ForeignKey("business_documents.id"), nullable=False, index=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    max_downloads = Column(Integer, nullable=False, default=5)
    download_count = Column(Integer, nullable=False, default=0)
    revoked_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class ReportHistory(Base):
    __tablename__ = "report_history"
    id = Column(Integer, primary_key=True, index=True)
    report_code = Column(String(40), unique=True, nullable=True, index=True)
    report_key = Column(String(80), nullable=False, index=True)
    report_title = Column(String(150), nullable=False)
    filters_json = Column(Text, nullable=True)
    snapshot_json = Column(Text, nullable=True)
    export_format = Column(String(10), nullable=False)
    requested_by = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    row_count = Column(Integer, nullable=False, default=0)
    generated_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    requester = relationship("User")


class ScheduledReport(Base):
    __tablename__ = "scheduled_reports"
    id = Column(Integer, primary_key=True, index=True)
    schedule_code = Column(String(40), unique=True, nullable=True, index=True)
    report_key = Column(String(80), nullable=False, index=True)
    filters_json = Column(Text, nullable=True)
    export_format = Column(String(10), nullable=False, default="PDF")
    frequency = Column(String(20), nullable=False)
    delivery_time = Column(String(5), nullable=False, default="09:00")
    recipients = Column(Text, nullable=False)
    timezone = Column(String(60), nullable=False, default="Asia/Kolkata")
    is_active = Column(Boolean, nullable=False, default=True, index=True)
    schedule_status = Column(String(20), nullable=False, default="Active", index=True)
    next_run_at = Column(DateTime, nullable=True, index=True)
    last_run_at = Column(DateTime, nullable=True)
    last_status = Column(String(30), nullable=True)
    last_error = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)
    creator = relationship("User")


# Part 4 governance tables. These are additive so existing module data remains
# compatible while deployments migrate from the original role string model.
class Permission(Base):
    __tablename__ = "permissions"
    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(100), unique=True, nullable=False, index=True)
    module = Column(String(50), nullable=False, index=True)
    action = Column(String(30), nullable=False)
    description = Column(String(255), nullable=True)


class RolePermission(Base):
    __tablename__ = "role_permissions"
    __table_args__ = (UniqueConstraint("role_id", "permission_id", name="uq_role_permission"),)
    id = Column(Integer, primary_key=True)
    role_id = Column(Integer, ForeignKey("roles.id"), nullable=False, index=True)
    permission_id = Column(Integer, ForeignKey("permissions.id"), nullable=False, index=True)
    allowed = Column(Boolean, nullable=False, default=True)
    role = relationship("Role", backref="permission_links")
    permission = relationship("Permission")


class UserSession(Base):
    __tablename__ = "user_sessions"
    id = Column(Integer, primary_key=True, index=True)
    session_code = Column(String(64), unique=True, nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    refresh_token_hash = Column(String(64), unique=True, nullable=False, index=True)
    ip_address = Column(String(50), nullable=True)
    device = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    last_seen_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    expires_at = Column(DateTime, nullable=False, index=True)
    revoked_at = Column(DateTime, nullable=True, index=True)
    user = relationship("User")


class PasswordResetCode(Base):
    __tablename__ = "password_reset_codes"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    code_hash = Column(String(64), nullable=False, index=True)
    reset_token_hash = Column(String(64), nullable=True, unique=True, index=True)
    expires_at = Column(DateTime, nullable=False, index=True)
    verified_at = Column(DateTime, nullable=True)
    used_at = Column(DateTime, nullable=True, index=True)
    attempts = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    user = relationship("User")


class SystemAuditEvent(Base):
    __tablename__ = "system_audit_events"
    id = Column(Integer, primary_key=True, index=True)
    log_code = Column(String(40), unique=True, nullable=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    user_email = Column(String(120), nullable=True, index=True)
    occurred_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    ip_address = Column(String(50), nullable=True)
    device = Column(String(255), nullable=True)
    module = Column(String(50), nullable=False, index=True)
    action = Column(String(80), nullable=False, index=True)
    old_value = Column(Text, nullable=True)
    new_value = Column(Text, nullable=True)
    status = Column(String(30), nullable=False, default="Success", index=True)
    user = relationship("User")


class SystemSetting(Base):
    __tablename__ = "system_settings"
    id = Column(Integer, primary_key=True, index=True)
    key = Column(String(100), unique=True, nullable=False, index=True)
    category = Column(String(50), nullable=False, index=True)
    value_json = Column(Text, nullable=True)
    is_sensitive = Column(Boolean, nullable=False, default=False)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)


class SystemTemplate(Base):
    __tablename__ = "system_templates"
    __table_args__ = (UniqueConstraint("template_type", "name", name="uq_system_template_type_name"),)
    id = Column(Integer, primary_key=True, index=True)
    template_type = Column(String(30), nullable=False, index=True)
    name = Column(String(120), nullable=False, index=True)
    subject = Column(String(255), nullable=True)
    body = Column(Text, nullable=False)
    version = Column(Integer, nullable=False, default=1)
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)


class LookupValue(Base):
    __tablename__ = "lookup_values"
    __table_args__ = (UniqueConstraint("category", "code", name="uq_lookup_category_code"),)
    id = Column(Integer, primary_key=True, index=True)
    category = Column(String(50), nullable=False, index=True)
    code = Column(String(80), nullable=False)
    label = Column(String(120), nullable=False)
    sort_order = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)


class Department(Base):
    __tablename__ = "departments"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False, index=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class Country(Base):
    __tablename__ = "countries"
    id = Column(Integer, primary_key=True, index=True)
    iso2 = Column(String(2), unique=True, nullable=False, index=True)
    name = Column(String(100), unique=True, nullable=False, index=True)
    is_active = Column(Boolean, nullable=False, default=True)


class State(Base):
    __tablename__ = "states"
    __table_args__ = (UniqueConstraint("country_id", "name", name="uq_state_country_name"),)
    id = Column(Integer, primary_key=True, index=True)
    country_id = Column(Integer, ForeignKey("countries.id"), nullable=False, index=True)
    code = Column(String(20), nullable=True)
    name = Column(String(100), nullable=False, index=True)
    is_active = Column(Boolean, nullable=False, default=True)


class City(Base):
    __tablename__ = "cities"
    __table_args__ = (UniqueConstraint("state_id", "name", name="uq_city_state_name"),)
    id = Column(Integer, primary_key=True, index=True)
    state_id = Column(Integer, ForeignKey("states.id"), nullable=False, index=True)
    name = Column(String(100), nullable=False, index=True)
    is_active = Column(Boolean, nullable=False, default=True)


class Industry(Base):
    __tablename__ = "industries"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), unique=True, nullable=False, index=True)
    is_active = Column(Boolean, nullable=False, default=True)


class BackupRecord(Base):
    __tablename__ = "backup_records"
    id = Column(Integer, primary_key=True, index=True)
    backup_code = Column(String(40), unique=True, nullable=True, index=True)
    backup_type = Column(String(30), nullable=False)
    status = Column(String(30), nullable=False, default="Pending")
    file_name = Column(String(255), nullable=True)
    size_bytes = Column(Integer, nullable=True)
    checksum = Column(String(64), nullable=True)
    error = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    completed_at = Column(DateTime, nullable=True)


class SalesTarget(Base):
    __tablename__ = "sales_targets"
    __table_args__ = (UniqueConstraint("period_start", "period_end", "sales_executive_id", name="uq_sales_target_period_user"),)
    id = Column(Integer, primary_key=True, index=True)
    period_start = Column(Date, nullable=False, index=True)
    period_end = Column(Date, nullable=False, index=True)
    sales_executive_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    target_amount = Column(Numeric(14, 2), nullable=False)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)


class DesignRequest(Base):
    __tablename__ = "design_requests"
    id = Column(Integer, primary_key=True, index=True)
    request_code = Column(String(40), unique=True, nullable=True, index=True)
    client_id = Column(Integer, ForeignKey("clients.id"), nullable=False, index=True)
    lead_id = Column(Integer, ForeignKey("leads.id"), nullable=True, unique=True, index=True)
    exhibition_id = Column(Integer, ForeignKey("exhibitions.id"), nullable=True, index=True)
    booth_id = Column(Integer, ForeignKey("booths.id"), nullable=True, index=True)
    booking_id = Column(Integer, ForeignKey("booth_bookings.id"), nullable=True, unique=True, index=True)
    sales_executive_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    assigned_designer_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)
    status = Column(String(40), nullable=False, default="New Request", index=True)
    current_stage = Column(String(40), nullable=False, default="New Request", index=True)
    open_sides = Column(Integer, nullable=False, default=1)
    design_requirements = Column(Text, nullable=True)
    branding_requirements = Column(Text, nullable=True)
    budget = Column(Numeric(14, 2), nullable=True)
    required_delivery_date = Column(Date, nullable=True, index=True)
    client_objectives = Column(Text, nullable=True)
    brand_guidelines = Column(Text, nullable=True)
    product_information = Column(Text, nullable=True)
    counters = Column(Integer, nullable=False, default=0)
    meeting_rooms = Column(Integer, nullable=False, default=0)
    storage_requirements = Column(Text, nullable=True)
    display_units = Column(Integer, nullable=False, default=0)
    tv_led_requirements = Column(Text, nullable=True)
    reception_desk = Column(Boolean, nullable=False, default=False)
    lighting_requirements = Column(Text, nullable=True)
    furniture_requirements = Column(Text, nullable=True)
    special_structures = Column(Text, nullable=True)
    previous_booth_references = Column(Text, nullable=True)
    material_specifications = Column(Text, nullable=True)
    electrical_requirements = Column(Text, nullable=True)
    fabrication_requirements = Column(Text, nullable=True)
    installation_requirements = Column(Text, nullable=True)
    final_version_id = Column(Integer, ForeignKey("design_versions.id"), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)
    client = relationship("Client")
    lead = relationship("Lead")
    exhibition = relationship("Exhibition")
    booth = relationship("Booth")
    booking = relationship("BoothBooking")
    sales_executive = relationship("User", foreign_keys=[sales_executive_id])
    assigned_designer = relationship("User", foreign_keys=[assigned_designer_id])


class DesignStageHistory(Base):
    __tablename__ = "design_stage_history"
    id = Column(Integer, primary_key=True, index=True)
    design_request_id = Column(Integer, ForeignKey("design_requests.id"), nullable=False, index=True)
    stage = Column(String(40), nullable=False, index=True)
    status = Column(String(30), nullable=False)
    responsible_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    deadline = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    responsible_user = relationship("User")


class DesignVersion(Base):
    __tablename__ = "design_versions"
    __table_args__ = (UniqueConstraint("design_request_id", "version_number", name="uq_design_request_version"),)
    id = Column(Integer, primary_key=True, index=True)
    design_request_id = Column(Integer, ForeignKey("design_requests.id"), nullable=False, index=True)
    version_number = Column(Integer, nullable=False)
    label = Column(String(100), nullable=False)
    document_id = Column(Integer, ForeignKey("business_documents.id"), nullable=False, unique=True)
    # First document remains in document_id for existing records; any other
    # files belonging to this same revision are stored as document ids here.
    extra_document_ids = Column(Text, nullable=True)
    status = Column(String(30), nullable=False, default="Draft", index=True)
    is_final = Column(Boolean, nullable=False, default=False)
    is_locked = Column(Boolean, nullable=False, default=False)
    uploaded_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    uploader = relationship("User")
    document = relationship("BusinessDocument")


class DesignFeedback(Base):
    __tablename__ = "design_feedback"
    id = Column(Integer, primary_key=True, index=True)
    design_request_id = Column(Integer, ForeignKey("design_requests.id"), nullable=False, index=True)
    design_version_id = Column(Integer, ForeignKey("design_versions.id"), nullable=False, index=True)
    feedback = Column(Text, nullable=False)
    feedback_type = Column(String(30), nullable=False, default="Client Feedback")
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False, index=True)
    creator = relationship("User")


class DesignTask(Base):
    __tablename__ = "design_tasks"
    id = Column(Integer, primary_key=True, index=True)
    task_code = Column(String(40), unique=True, nullable=True, index=True)
    design_request_id = Column(Integer, ForeignKey("design_requests.id"), nullable=False, index=True)
    title = Column(String(180), nullable=False)
    description = Column(Text, nullable=True)
    assigned_to = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    deadline = Column(DateTime, nullable=False, index=True)
    status = Column(String(30), nullable=False, default="Pending", index=True)
    completed_at = Column(DateTime, nullable=True)
    submitted_at = Column(DateTime, nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    reviewed_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    review_feedback = Column(Text, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.datetime.utcnow, onupdate=datetime.datetime.utcnow, nullable=False)
    assignee = relationship("User", foreign_keys=[assigned_to])
    creator = relationship("User", foreign_keys=[created_by])
    reviewer = relationship("User", foreign_keys=[reviewed_by])


class ProductionHandover(Base):
    __tablename__ = "production_handovers"
    id = Column(Integer, primary_key=True, index=True)
    handover_code = Column(String(40), unique=True, nullable=True, index=True)
    design_request_id = Column(Integer, ForeignKey("design_requests.id"), nullable=False, unique=True, index=True)
    final_version_id = Column(Integer, ForeignKey("design_versions.id"), nullable=False)
    approved_dimensions = Column(String(100), nullable=False)
    material_specifications = Column(Text, nullable=True)
    branding_artwork = Column(Text, nullable=True)
    electrical_requirements = Column(Text, nullable=True)
    furniture_requirements = Column(Text, nullable=True)
    fabrication_requirements = Column(Text, nullable=True)
    installation_requirements = Column(Text, nullable=True)
    handed_over_by = Column(Integer, ForeignKey("users.id"), nullable=False)
    handed_over_at = Column(DateTime, default=datetime.datetime.utcnow, nullable=False)
    handover_by = relationship("User")
