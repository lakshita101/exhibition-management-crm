from datetime import datetime

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import User, UserSession
from app.utils import decode_token
from app.rbac import has_permission

security = HTTPBearer()

def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db)
) -> User:
    token = credentials.credentials
    payload = decode_token(token)

    if not payload or payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload.get("sub")
    user = db.query(User).filter(User.id == int(user_id)).first()

    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="This account is inactive")
    session_code = payload.get("sid")
    if session_code:
        session = db.query(UserSession).filter(UserSession.session_code == session_code, UserSession.user_id == user.id).first()
        if not session or session.revoked_at or session.expires_at <= datetime.utcnow():
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session revoked or expired",
                headers={"WWW-Authenticate": "Bearer"},
            )
        
    return user

def _role_alias(name: str) -> str:
    return {"Admin": "Administrator", "Finance": "Finance Team"}.get(name, name)


def require_role(allowed_roles: list[str]):
    normalized = {_role_alias(name) for name in allowed_roles}
    def role_checker(request: Request, current_user: User = Depends(get_current_user)):
        current_role = _role_alias(current_user.role.name)
        # Administrator override is an explicit SRS rule. The Managing Director
        # receives read-only access to operational screens, never mutations.
        director_read = current_role == "Managing Director" and request.method in {"GET", "HEAD", "OPTIONS"}
        if current_role != "Administrator" and current_role not in normalized and not director_read:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied: Requires one of {allowed_roles} roles"
            )
        path_parts = [part for part in request.url.path.split("/") if part]
        core_modules = {"leads", "clients", "exhibitions", "booths", "quotations", "invoices", "tasks", "documents", "notifications", "communications", "reports", "designs"}
        module = next((part for part in path_parts if part in core_modules), None)
        if module and current_role != "Administrator":
            action = {"GET": "read", "HEAD": "read", "POST": "create", "PUT": "update", "PATCH": "update", "DELETE": "delete"}.get(request.method, "read")
            lowered = set(path_parts)
            if "approve" in lowered or "reject" in lowered: action = "approve"
            elif "archive" in lowered or "restore" in lowered: action = "archive"
            elif "export" in lowered: action = "export"
            elif "print" in lowered: action = "print"
            # Report execution is a read-only calculation; POST only carries filters.
            elif module == "reports" and "run" in lowered: action = "read"
            required = f"{module}.{action}"
            if not has_permission(current_user.role, required):
                raise HTTPException(status_code=403, detail=f"Permission denied: {required}")
        return current_user
    return role_checker


def require_permission(permission_code: str):
    def permission_checker(current_user: User = Depends(get_current_user)):
        if not has_permission(current_user.role, permission_code):
            raise HTTPException(status_code=403, detail=f"Permission denied: {permission_code}")
        return current_user
    return permission_checker
