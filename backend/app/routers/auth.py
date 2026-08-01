from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status, Request
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import User, AuditLog
from app import schemas, utils, dependencies

router = APIRouter(prefix="/auth", tags=["Auth"])

# Simple in-memory blacklist for demonstration
BLACK_LISTED_TOKENS = set()
MAX_CONSECUTIVE_LOGIN_FAILURES = 5
ACCOUNT_LOCK_DURATION = timedelta(minutes=30)

def log_attempt(db: Session, email: str, status_msg: str, ip: str):
    log = AuditLog(email=email, status=status_msg, ip_address=ip)
    db.add(log)
    db.commit()

def account_locked_error(locked_until: datetime) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_423_LOCKED,
        detail={
            "message": "Your account is blocked. Try again after 30 minutes.",
            "locked_until": f"{locked_until.isoformat()}Z",
        },
    )

@router.post("/login", response_model=schemas.TokenResponse)
def login(request_data: schemas.LoginRequest, request: Request, db: Session = Depends(get_db)):
    print(request_data)
    print(utils.hash_password("admin123"))
    client_ip = request.client.host
    user = db.query(User).filter(User.email == request_data.email).first()
    now = datetime.utcnow()

    if user and user.locked_until:
        if user.locked_until > now:
            log_attempt(db, request_data.email, "FAILED_ACCOUNT_LOCKED", client_ip)
            raise account_locked_error(user.locked_until)
        user.failed_login_attempts = 0
        user.locked_until = None
        db.commit()

    if not user or not utils.verify_password(request_data.password, user.password_hash):
        if user:
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= MAX_CONSECUTIVE_LOGIN_FAILURES:
                user.locked_until = now + ACCOUNT_LOCK_DURATION
                db.commit()
                log_attempt(db, request_data.email, "FAILED_ACCOUNT_LOCKED", client_ip)
                raise account_locked_error(user.locked_until)
            db.commit()
        log_attempt(db, request_data.email, "FAILED_INVALID_CREDENTIALS", client_ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password"
        )

    if not user.is_active:
        log_attempt(db, request_data.email, "FAILED_INACTIVE_ACCOUNT", client_ip)
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="This account has been deactivated")

    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()

    # Generate JWT tokens
    token_payload = {"sub": str(user.id), "role": user.role.name}
    access_token = utils.create_access_token(token_payload)
    refresh_token = utils.create_refresh_token(token_payload)

    log_attempt(db, request_data.email, "LOGIN_SUCCESS", client_ip)

    user_info = schemas.UserResponse(
        id=user.id,
        name=user.name,
        email=user.email,
        department=user.department,
        role=user.role.name,
        is_active=user.is_active,
    )

    return schemas.TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user=user_info
    )

@router.post("/refresh")
def refresh_token(body: schemas.RefreshTokenRequest, db: Session = Depends(get_db)):
    if body.refresh_token in BLACK_LISTED_TOKENS:
        raise HTTPException(status_code=401, detail="Refresh token revoked")

    payload = utils.decode_token(body.refresh_token)
    if not payload or payload.get("type") != "refresh":
        raise HTTPException(status_code=401, detail="Invalid refresh token")

    user_id = payload.get("sub")
    user = db.query(User).filter(User.id == int(user_id)).first()

    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    new_access_token = utils.create_access_token({"sub": str(user.id), "role": user.role.name})
    return {"access_token": new_access_token, "token_type": "bearer"}

@router.post("/logout")
def logout(body: schemas.RefreshTokenRequest):
    BLACK_LISTED_TOKENS.add(body.refresh_token)
    return {"message": "Successfully logged out"}

@router.post("/forgot-password")
def forgot_password(body: schemas.ForgotPasswordRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email).first()
    if not user:
        return {"message": "If the email exists, a password reset link has been sent."}
    
    reset_token = utils.create_access_token({"sub": str(user.id), "type": "reset"})
    # Here you would trigger an email sender (e.g., SendGrid/SMTP)
    return {"message": "Reset token generated", "debug_reset_token": reset_token}

@router.post("/reset-password")
def reset_password(body: schemas.ResetPasswordRequest, db: Session = Depends(get_db)):
    payload = utils.decode_token(body.token)
    if not payload or payload.get("type") != "reset":
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")

    user = db.query(User).filter(User.id == int(payload.get("sub"))).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    user.password_hash = utils.hash_password(body.new_password)
    user.failed_login_attempts = 0
    user.locked_until = None
    db.commit()
    return {"message": "Password successfully updated"}
