from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, field_validator
from typing import Any, Optional
import re

PASSWORD_PATTERN = re.compile(r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{8,}$')


def strong_password(value: str) -> str:
    if not PASSWORD_PATTERN.match(value):
        raise ValueError("Password must be at least 8 characters and include uppercase, lowercase, number and special character")
    return value

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class UserResponse(BaseModel):
    id: int
    name: str
    email: str
    department: Optional[str]
    role: str
    is_active: bool
    profile_photo: Optional[str] = None

    class Config:
        from_attributes = True

class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserResponse

class RefreshTokenRequest(BaseModel):
    refresh_token: str

class ForgotPasswordRequest(BaseModel):
    email: EmailStr

class VerifyResetCodeRequest(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^\d{6}$")

class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


class AdminUserCreate(BaseModel):
    name: str
    email: EmailStr
    password: str
    department: Optional[str] = None
    role: str


class AdminUserUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[EmailStr] = None
    department: Optional[str] = None
    role: Optional[str] = None

class AccountStatusUpdate(BaseModel):
    is_active: bool

class AdminPasswordReset(BaseModel):
    new_password: str


class ProfileUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[EmailStr] = None
    department: Optional[str] = None

class RoleResponse(BaseModel):
    id: int
    name: str
    permissions: Optional[str] = None
    parent_role_id: Optional[int] = None
    parent_role_name: Optional[str] = None

class LeadSummaryResponse(BaseModel):
    total_leads: int
    active_leads: int
    new_leads: int
    lost_leads: int
    converted_leads: int
    exhibitions: list[str]
    refreshed_at: datetime

class DashboardResponse(BaseModel):
    sales: dict[str, int]
    customers: dict[str, int]
    exhibitions_summary: dict[str, int]
    financial: dict[str, float | int]
    tasks: dict[str, int]
    charts: dict[str, list[dict[str, Any]]]
    exhibitions: list[str]
    refreshed_at: datetime

class LeadCreate(BaseModel):
    company_name: str = Field(min_length=1, max_length=150)
    contact_person: str = Field(min_length=1)
    email: EmailStr
    mobile_number: str = Field(min_length=1)
    country: str = Field(min_length=1)
    city: str = Field(min_length=1)
    industry: str = Field(min_length=1)
    lead_source: str = Field(min_length=1)
    priority: str = Field(min_length=1)
    status: str = Field(min_length=1)
    expected_revenue: float = Field(ge=0)
    follow_up_date: datetime
    notes: str = Field(min_length=1)
    exhibition: Optional[str] = None
    assigned_executive_id: Optional[int] = None
    allow_duplicate_mobile: bool = False

    @field_validator("company_name", "contact_person", "country", "city", "industry", "lead_source", "priority", "status", "notes")
    @classmethod
    def fields_must_not_be_blank(cls, value: str):
        if not value.strip():
            raise ValueError("This field is required")
        return value.strip()

    @field_validator("mobile_number")
    @classmethod
    def mobile_must_have_ten_digits(cls, value: str):
        digits = "".join(character for character in value if character.isdigit())
        if len(digits) < 10:
            raise ValueError("Mobile number must contain at least 10 digits")
        return value.strip()

    @field_validator("follow_up_date")
    @classmethod
    def follow_up_must_be_future(cls, value: datetime):
        comparable_now = datetime.now(value.tzinfo) if value.tzinfo else datetime.now()
        if value <= comparable_now:
            raise ValueError("Follow-up date must be in the future")
        return value

class LeadUpdate(BaseModel):
    company_name: Optional[str] = None
    contact_person: Optional[str] = None
    email: Optional[EmailStr] = None
    mobile_number: Optional[str] = None
    country: Optional[str] = None
    city: Optional[str] = None
    industry: Optional[str] = None
    lead_source: Optional[str] = None
    priority: Optional[str] = None
    status: Optional[str] = None
    expected_revenue: Optional[float] = Field(default=None, ge=0)
    follow_up_date: Optional[datetime] = None
    notes: Optional[str] = None
    exhibition: Optional[str] = None
    allow_duplicate_mobile: bool = False

class LeadResponse(BaseModel):
    id: int
    lead_id: str
    company_name: str
    contact_person: Optional[str]
    email: Optional[str]
    mobile_number: Optional[str]
    country: Optional[str]
    city: Optional[str]
    industry: Optional[str]
    lead_source: Optional[str]
    assigned_executive: Optional[str]
    assigned_executive_id: Optional[int]
    priority: str
    status: str
    expected_revenue: float
    follow_up_date: Optional[datetime]
    notes: Optional[str]
    exhibition: Optional[str]
    is_archived: bool
    created_at: datetime
    design_request_id: Optional[int] = None
    design_stage: Optional[str] = None
    client_id: Optional[int] = None
    client_workflow_stage: Optional[str] = None
    quotation_id: Optional[int] = None
    quotation_number: Optional[str] = None
    quotation_status: Optional[str] = None
    invoice_id: Optional[int] = None
    invoice_number: Optional[str] = None
    invoice_status: Optional[str] = None
    payment_status: Optional[str] = None
    amount_paid: Optional[float] = None
    balance_due: Optional[float] = None

class ActivityCreate(BaseModel):
    activity_type: str
    description: str = Field(min_length=1)

class FollowUpCreate(BaseModel):
    due_at: datetime
    notes: Optional[str] = None

class FollowUpComplete(BaseModel):
    outcome: str = Field(min_length=1)

class LeadAssignment(BaseModel):
    executive_id: Optional[int] = None
    
class ForgotPasswordRequest(BaseModel):
    email: EmailStr
