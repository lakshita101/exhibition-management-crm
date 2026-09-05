from datetime import datetime, timedelta
import hashlib
import hmac
import os
import secrets
from app import email_transport as smtplib
import uuid
from email.message import EmailMessage
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import User, AuditLog, UserSession, PasswordResetCode
from app.audit import record_audit
from app import schemas, utils, dependencies
from app.settings_service import validate_password
from app.settings_service import smtp_settings
from app.config import application_secret
from app.storage import delete as delete_file, file_response, write_bytes

router = APIRouter(prefix="/auth", tags=["Auth"])

MAX_CONSECUTIVE_LOGIN_FAILURES = 5
ACCOUNT_LOCK_DURATION = timedelta(minutes=30)
RESET_CODE_LIFETIME = timedelta(minutes=10)
RESET_CODE_MAX_ATTEMPTS = 5


def _reset_hash(value: str) -> str:
    secret = application_secret()
    return hashlib.sha256(f"{secret}:{value}".encode()).hexdigest()


def _send_reset_code(db: Session, recipient: str, code: str):
    config = smtp_settings(db)
    if not config["host"] or not config["sender"]:
        raise RuntimeError("Email is not configured. Ask an administrator to configure SMTP in Settings.")
    message = EmailMessage()
    message["From"] = config["sender"]
    message["To"] = recipient
    message["Subject"] = "Your Globesctive CRM password verification code"
    message.set_content(
        f"Your password verification code is {code}.\n\n"
        "It expires in 10 minutes and can be used only once. "
        "If you did not request this code, you can ignore this email."
    )
    smtp_class = smtplib.SMTP_SSL if config["use_ssl"] else smtplib.SMTP
    with smtp_class(config["host"], config["port"], timeout=20) as server:
        if not config["use_ssl"] and config["use_tls"]:
            server.starttls()
        if config["username"]:
            server.login(config["username"], config["password"] or "")
        server.send_message(message)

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

def serialize_user(user: User) -> schemas.UserResponse:
    profile_photo = user.profile_photo
    if profile_photo and profile_photo.startswith("/uploads/"):
        profile_photo = f"/auth/profile-photos/{Path(profile_photo).name}"
    return schemas.UserResponse(
        id=user.id,
        name=user.name,
        email=user.email,
        department=user.department,
        role=user.role.name,
        is_active=user.is_active,
        profile_photo=profile_photo,
    )

@router.post("/login", response_model=schemas.TokenResponse)
def login(request_data: schemas.LoginRequest, request: Request, db: Session = Depends(get_db)):
    client_ip = request.client.host if request.client else None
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
    session_code = uuid.uuid4().hex
    token_payload = {"sub": str(user.id), "role": user.role.name, "sid": session_code}
    access_token = utils.create_access_token(token_payload)
    refresh_token = utils.create_refresh_token(token_payload)
    refresh_payload = utils.decode_token(refresh_token)
    db.add(UserSession(
        session_code=session_code,
        user_id=user.id,
        refresh_token_hash=hashlib.sha256(refresh_token.encode()).hexdigest(),
        ip_address=client_ip,
        device=request.headers.get("user-agent", "")[:255],
        expires_at=datetime.utcfromtimestamp(refresh_payload["exp"]),
    ))
    record_audit(db, module="Authentication", action="Login", user=user, request=request)
    db.commit()

    log_attempt(db, request_data.email, "LOGIN_SUCCESS", client_ip)

    user_info = serialize_user(user)

    return schemas.TokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        user=user_info
    )

@router.patch("/me", response_model=schemas.UserResponse)
def update_profile(
    payload: schemas.ProfileUpdate,
    request: Request,
    current_user: User = Depends(dependencies.get_current_user),
    db: Session = Depends(get_db),
):
    changes = payload.model_dump(exclude_unset=True)
    if "email" in changes and db.query(User).filter(User.email == changes["email"], User.id != current_user.id).first():
        raise HTTPException(status_code=409, detail="A user with this email already exists")
    old = {field: getattr(current_user, field) for field in changes}
    for field, value in changes.items():
        setattr(current_user, field, value)
    record_audit(db, module="Users", action="Profile updated", user=current_user, request=request, old_value=old, new_value=changes)
    db.commit()
    db.refresh(current_user)
    return serialize_user(current_user)

@router.post("/me/profile-photo", response_model=schemas.UserResponse)
async def upload_profile_photo(
    photo: UploadFile = File(...),
    current_user: User = Depends(dependencies.get_current_user),
    db: Session = Depends(get_db),
):
    allowed_types = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
    if photo.content_type not in allowed_types:
        raise HTTPException(status_code=415, detail="Use a JPG, PNG, or WebP image")

    content = await photo.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Profile photo must be 5 MB or smaller")

    suffix = allowed_types[photo.content_type]
    filename = f"profile-{current_user.id}{suffix}"
    if current_user.profile_photo:
        previous = Path(current_user.profile_photo).name
        if previous != filename:
            delete_file("uploads", previous)
    write_bytes("uploads", filename, content, photo.content_type)
    current_user.profile_photo = f"/auth/profile-photos/{filename}"
    db.commit()
    db.refresh(current_user)
    return serialize_user(current_user)

@router.delete("/me/profile-photo", response_model=schemas.UserResponse)
def remove_profile_photo(
    current_user: User = Depends(dependencies.get_current_user),
    db: Session = Depends(get_db),
):
    if current_user.profile_photo:
        delete_file("uploads", Path(current_user.profile_photo).name)
        current_user.profile_photo = None
        db.commit()
        db.refresh(current_user)
    return serialize_user(current_user)


@router.get("/profile-photos/{filename}")
def profile_photo(filename: str):
    return file_response("uploads", filename, filename=filename, inline=True)

@router.post("/refresh")
def refresh_token(body: schemas.RefreshTokenRequest, db: Session = Depends(get_db)):
    payload = utils.decode_token(body.refresh_token)
    if not payload or payload.get("type") != "refresh":
        raise HTTPException(status_code=401, detail="Invalid refresh token")

    token_hash = hashlib.sha256(body.refresh_token.encode()).hexdigest()
    session = db.query(UserSession).filter(UserSession.refresh_token_hash == token_hash).first()
    if not session or session.revoked_at or session.expires_at <= datetime.utcnow():
        raise HTTPException(status_code=401, detail="Refresh token revoked or expired")
    user_id = payload.get("sub")
    user = db.query(User).filter(User.id == int(user_id)).first()

    if not user or not user.is_active:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.get("sid") and payload["sid"] != session.session_code:
        raise HTTPException(status_code=401, detail="Refresh token does not belong to this session")

    # Rotate refresh tokens so a previously used token cannot be replayed.
    token_payload = {"sub": str(user.id), "role": user.role.name, "sid": session.session_code}
    new_access_token = utils.create_access_token(token_payload)
    new_refresh_token = utils.create_refresh_token(token_payload)
    new_refresh_payload = utils.decode_token(new_refresh_token)
    session.refresh_token_hash = hashlib.sha256(new_refresh_token.encode()).hexdigest()
    session.last_seen_at = datetime.utcnow()
    session.expires_at = datetime.utcfromtimestamp(new_refresh_payload["exp"])
    db.commit()
    return {"access_token": new_access_token, "refresh_token": new_refresh_token, "token_type": "bearer"}

@router.post("/logout")
def logout(body: schemas.RefreshTokenRequest, request: Request, db: Session = Depends(get_db)):
    token_hash = hashlib.sha256(body.refresh_token.encode()).hexdigest()
    session = db.query(UserSession).filter(UserSession.refresh_token_hash == token_hash).first()
    if session and not session.revoked_at:
        session.revoked_at = datetime.utcnow()
        user = db.query(User).filter(User.id == session.user_id).first()
        record_audit(db, module="Authentication", action="Logout", user=user, request=request)
        db.commit()
    return {"message": "Successfully logged out"}

@router.post("/forgot-password")
def forgot_password(body: schemas.ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email).first()
    if not user:
        return {"message": "If the email is registered, a verification code has been sent."}

    now = datetime.utcnow()
    db.query(PasswordResetCode).filter(
        PasswordResetCode.user_id == user.id,
        PasswordResetCode.used_at.is_(None),
    ).update({"used_at": now}, synchronize_session=False)
    code = f"{secrets.randbelow(1_000_000):06d}"
    reset = PasswordResetCode(
        user_id=user.id,
        code_hash=_reset_hash(f"{user.id}:{code}"),
        expires_at=now + RESET_CODE_LIFETIME,
    )
    db.add(reset)
    db.flush()
    try:
        _send_reset_code(db, user.email, code)
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=502, detail=f"Unable to send verification code: {exc}") from exc
    record_audit(db, module="Authentication", action="Password reset code requested", user=user, request=request)
    db.commit()
    return {"message": "If the email is registered, a verification code has been sent."}


@router.post("/verify-reset-code")
def verify_reset_code(body: schemas.VerifyResetCodeRequest, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == body.email).first()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired verification code")
    now = datetime.utcnow()
    reset = db.query(PasswordResetCode).filter(
        PasswordResetCode.user_id == user.id,
        PasswordResetCode.used_at.is_(None),
        PasswordResetCode.verified_at.is_(None),
    ).order_by(PasswordResetCode.created_at.desc()).first()
    if not reset or reset.expires_at <= now or reset.attempts >= RESET_CODE_MAX_ATTEMPTS:
        raise HTTPException(status_code=400, detail="Invalid or expired verification code")
    if not hmac.compare_digest(reset.code_hash, _reset_hash(f"{user.id}:{body.code}")):
        reset.attempts += 1
        db.commit()
        raise HTTPException(status_code=400, detail="Invalid or expired verification code")
    token = secrets.token_urlsafe(32)
    reset.verified_at = now
    reset.reset_token_hash = _reset_hash(token)
    db.commit()
    return {"reset_token": token, "message": "Code verified. You can now create a new password."}

@router.post("/reset-password")
def reset_password(body: schemas.ResetPasswordRequest, request: Request, db: Session = Depends(get_db)):
    now = datetime.utcnow()
    reset = db.query(PasswordResetCode).filter(
        PasswordResetCode.reset_token_hash == _reset_hash(body.token),
        PasswordResetCode.verified_at.is_not(None),
        PasswordResetCode.used_at.is_(None),
        PasswordResetCode.expires_at > now,
    ).first()
    if not reset:
        raise HTTPException(status_code=400, detail="Invalid or expired password reset authorization")
    user = db.query(User).filter(User.id == reset.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    try: validate_password(db, body.new_password)
    except ValueError as exc: raise HTTPException(422, str(exc)) from exc
    user.password_hash = utils.hash_password(body.new_password)
    user.failed_login_attempts = 0
    user.locked_until = None
    reset.used_at = now
    db.query(UserSession).filter(UserSession.user_id == user.id, UserSession.revoked_at.is_(None)).update({"revoked_at": datetime.utcnow()})
    record_audit(db, module="Authentication", action="Password changed", user=user, request=request)
    db.commit()
    return {"message": "Password successfully updated"}

    
