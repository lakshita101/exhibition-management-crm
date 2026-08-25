from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import case, func
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.dependencies import get_current_user, require_role
from app.models import Lead, Role, User
from app.schemas import AdminPasswordReset, AdminUserCreate, AdminUserUpdate, AccountStatusUpdate, LeadSummaryResponse, RoleResponse, UserResponse
from app.utils import hash_password
from app.audit import record_audit
from app.settings_service import validate_password

router = APIRouter(prefix="/api/admin", tags=["Administration"])
ROLES_BY_DEPARTMENT = {
    "Management": {"Administrator", "Managing Director"},
    "Sales": {"Sales Manager", "Sales Executive"},
    "Finance": {"Finance Team"},
    "Design": {"Design Team"},
}


def validate_department_role(department: str | None, role_name: str) -> None:
    if role_name not in ROLES_BY_DEPARTMENT.get(department or "", set()):
        raise HTTPException(status_code=422, detail="Select a role that belongs to the chosen department")

def serialize_user(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        name=user.name,
        email=user.email,
        department=user.department,
        role=user.role.name,
        is_active=user.is_active,
        profile_photo=user.profile_photo,
    )

def get_role(db: Session, role_name: str) -> Role:
    role = db.query(Role).filter(Role.name == role_name).first()
    if not role:
        raise HTTPException(status_code=422, detail=f"Unknown role: {role_name}")
    return role

def get_user(db: Session, user_id: int) -> User:
    user = db.query(User).options(joinedload(User.role)).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user

@router.get("/dashboard/leads/summary", response_model=LeadSummaryResponse)
def lead_sales_summary(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    exhibition: str | None = Query(default=None),
    current_user: User = Depends(require_role(["Sales Manager"])),
    db: Session = Depends(get_db),
):
    scoped_query = db.query(Lead)
    exhibitions = [value for (value,) in scoped_query.with_entities(Lead.exhibition).distinct().order_by(Lead.exhibition).all() if value]
    query = scoped_query
    if start_date:
        query = query.filter(Lead.created_at >= datetime.combine(start_date, time.min))
    if end_date:
        query = query.filter(Lead.created_at < datetime.combine(end_date + timedelta(days=1), time.min))
    if exhibition and exhibition != "all":
        query = query.filter(Lead.exhibition == exhibition)

    totals = query.with_entities(
        func.count(Lead.id),
        func.sum(case((Lead.status == "Active", 1), else_=0)),
        func.sum(case((Lead.status == "New", 1), else_=0)),
        func.sum(case((Lead.status == "Lost", 1), else_=0)),
        func.sum(case((Lead.status == "Converted", 1), else_=0)),
    ).one()
    return LeadSummaryResponse(
        total_leads=totals[0] or 0,
        active_leads=totals[1] or 0,
        new_leads=totals[2] or 0,
        lost_leads=totals[3] or 0,
        converted_leads=totals[4] or 0,
        exhibitions=exhibitions,
        refreshed_at=datetime.utcnow(),
    )

@router.get("/roles", response_model=list[RoleResponse], dependencies=[Depends(require_role(["Administrator"]))])
def list_roles(db: Session = Depends(get_db)):
    roles = db.query(Role).options(joinedload(Role.parent_role)).order_by(Role.parent_role_id, Role.name).all()
    return [
        RoleResponse(
            id=role.id,
            name=role.name,
            permissions=role.permissions,
            parent_role_id=role.parent_role_id,
            parent_role_name=role.parent_role.name if role.parent_role else None,
        )
        for role in roles
    ]

@router.get("/users", response_model=list[UserResponse], dependencies=[Depends(require_role(["Administrator"]))])
def list_users(db: Session = Depends(get_db)):
    users = db.query(User).options(joinedload(User.role)).order_by(User.name).all()
    return [serialize_user(user) for user in users]

@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_role(["Administrator"]))])
def create_user(payload: AdminUserCreate, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        try: validate_password(db, payload.password)
        except ValueError as exc: raise HTTPException(422, str(exc)) from exc
        if db.query(User).filter(User.email == payload.email).first():
            raise HTTPException(status_code=409, detail="A user with this email already exists")
        validate_department_role(payload.department, payload.role)
        user = User(
            name=payload.name,
            email=payload.email,
            password_hash=hash_password(payload.password),
            department=payload.department,
            role=get_role(db, payload.role),
            is_active=True,
        )
        db.add(user)
        db.flush()
        record_audit(db, module="Users", action="User created", user=current_user, request=request, new_value={"id": user.id, "email": user.email, "role": user.role.name})
        db.commit()
        db.refresh(user)
        return serialize_user(user)
    except Exception:
        db.rollback()   
        raise

@router.patch("/users/{user_id}", response_model=UserResponse, dependencies=[Depends(require_role(["Administrator"]))])
def update_user(user_id: int, payload: AdminUserUpdate, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user = get_user(db, user_id)
    old = {"name": user.name, "email": user.email, "department": user.department, "role": user.role.name}
    changes = payload.model_dump(exclude_unset=True)
    validate_department_role(changes.get("department", user.department), changes.get("role", user.role.name))
    if "email" in changes and db.query(User).filter(User.email == changes["email"], User.id != user_id).first():
        raise HTTPException(status_code=409, detail="A user with this email already exists")
    if "role" in changes:
        user.role = get_role(db, changes.pop("role"))
    for field, value in changes.items():
        setattr(user, field, value)
    record_audit(db, module="Users", action="User updated", user=current_user, request=request, old_value=old, new_value={"name": user.name, "email": user.email, "department": user.department, "role": user.role.name})
    db.commit()
    db.refresh(user)
    return serialize_user(user)

@router.patch("/users/{user_id}/status", response_model=UserResponse, dependencies=[Depends(require_role(["Administrator"]))])
def set_account_status(user_id: int, payload: AccountStatusUpdate, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user = get_user(db, user_id)
    if user.id == current_user.id and not payload.is_active:
        raise HTTPException(status_code=400, detail="You cannot deactivate your own account")
    user.is_active = payload.is_active
    record_audit(db, module="Users", action="Account activated" if payload.is_active else "Account deactivated", user=current_user, request=request, old_value={"is_active": not payload.is_active}, new_value={"is_active": payload.is_active})
    db.commit()
    db.refresh(user)
    return serialize_user(user)

@router.post("/users/{user_id}/reset-password", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_role(["Administrator"]))])
def admin_reset_password(user_id: int, payload: AdminPasswordReset, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user = get_user(db, user_id)
    try: validate_password(db, payload.new_password)
    except ValueError as exc: raise HTTPException(422, str(exc)) from exc
    user.password_hash = hash_password(payload.new_password)
    user.failed_login_attempts = 0
    user.locked_until = None
    record_audit(db, module="Users", action="Password reset by administrator", user=current_user, request=request, new_value={"target_user_id": user.id})
    db.commit()

@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_role(["Administrator"]))])
def delete_user(user_id: int, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user = get_user(db, user_id)
    if user.id == current_user.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own account")
    # Preserve relational and audit integrity: user deletion is a soft deletion.
    user.is_active = False
    record_audit(db, module="Users", action="User soft deleted", user=current_user, request=request, old_value={"target_user_id": user.id, "is_active": True}, new_value={"is_active": False})
    db.commit()
