from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.dependencies import get_current_user, require_role
from app.models import Role, User
from app.schemas import AdminPasswordReset, AdminUserCreate, AdminUserUpdate, AccountStatusUpdate, UserResponse
from app.utils import hash_password

router = APIRouter(prefix="/api/admin", tags=["Administration"])

def serialize_user(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        name=user.name,
        email=user.email,
        department=user.department,
        role=user.role.name,
        is_active=user.is_active,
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

@router.get("/users", response_model=list[UserResponse], dependencies=[Depends(require_role(["Administrator"]))])
def list_users(db: Session = Depends(get_db)):
    users = db.query(User).options(joinedload(User.role)).order_by(User.name).all()
    return [serialize_user(user) for user in users]

@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_role(["Administrator"]))])
def create_user(payload: AdminUserCreate, db: Session = Depends(get_db)):
    try:
        print(payload)
        if db.query(User).filter(User.email == payload.email).first():
            raise HTTPException(status_code=409, detail="A user with this email already exists")
        user = User(
            name=payload.name,
            email=payload.email,
            password_hash=hash_password(payload.password),
            department=payload.department,
            role=get_role(db, payload.role),
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return serialize_user(user)
    except Exception as e:
        db.rollback()   
        print("Issue:", e)
        raise

@router.patch("/users/{user_id}", response_model=UserResponse, dependencies=[Depends(require_role(["Administrator"]))])
def update_user(user_id: int, payload: AdminUserUpdate, db: Session = Depends(get_db)):
    user = get_user(db, user_id)
    changes = payload.model_dump(exclude_unset=True)
    if "email" in changes and db.query(User).filter(User.email == changes["email"], User.id != user_id).first():
        raise HTTPException(status_code=409, detail="A user with this email already exists")
    if "role" in changes:
        user.role = get_role(db, changes.pop("role"))
    for field, value in changes.items():
        setattr(user, field, value)
    db.commit()
    db.refresh(user)
    return serialize_user(user)

@router.patch("/users/{user_id}/status", response_model=UserResponse, dependencies=[Depends(require_role(["Administrator"]))])
def set_account_status(user_id: int, payload: AccountStatusUpdate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user = get_user(db, user_id)
    if user.id == current_user.id and not payload.is_active:
        raise HTTPException(status_code=400, detail="You cannot deactivate your own account")
    user.is_active = payload.is_active
    db.commit()
    db.refresh(user)
    return serialize_user(user)

@router.post("/users/{user_id}/reset-password", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_role(["Administrator"]))])
def admin_reset_password(user_id: int, payload: AdminPasswordReset, db: Session = Depends(get_db)):
    user = get_user(db, user_id)
    user.password_hash = hash_password(payload.new_password)
    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()

@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_role(["Administrator"]))])
def delete_user(user_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user = get_user(db, user_id)
    if user.id == current_user.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own account")
    db.delete(user)
    db.commit()