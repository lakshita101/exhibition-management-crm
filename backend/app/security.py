import os
import json
import time
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse


def _audit_event_name(method: str, path: str) -> tuple[str, str]:
    """Translate mutating API calls into the business events named by the SRS."""
    normalized = path.rstrip("/")
    rules = (
        (method == "POST" and normalized == "/api/leads", "Leads", "Lead Creation"),
        (method in {"PUT", "PATCH"} and normalized.startswith("/api/clients/"), "Clients", "Client Updates"),
        (method == "POST" and "quotation" in normalized and "approv" in normalized, "Quotations", "Quotation Approval"),
        (method == "POST" and normalized.startswith("/api/invoices/") and "generat" in normalized, "Invoices", "Invoice Generation"),
        (method == "POST" and ("payment" in normalized or normalized.startswith("/api/payments")), "Payments", "Payment Recording"),
        (method == "POST" and ("booking" in normalized or "booth" in normalized) and "confirm" in normalized, "Bookings", "Booking Confirmation"),
        (method == "POST" and normalized.startswith("/api/reports/") and "export" in normalized, "Reports", "Report Export"),
    )
    for matches, module, action in rules:
        if matches:
            return module, action
    module = next((part for part in normalized.split("/") if part in {"leads", "clients", "exhibitions", "booths", "quotations", "invoices", "payments", "tasks", "documents", "notifications", "communications", "reports", "designs"}), "API")
    return module.title(), f"{method} {path}"


class SecurityMiddleware:
    def __init__(self, app):
        self.app = app
        self.login_attempts = defaultdict(deque)
        self.api_attempts = defaultdict(deque)
        self.limit = int(os.getenv("LOGIN_RATE_LIMIT", "20"))
        self.window = int(os.getenv("LOGIN_RATE_WINDOW_SECONDS", "60"))
        self.api_limit = int(os.getenv("API_RATE_LIMIT", "300"))

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope, receive=receive)
        path = scope.get("path", "")
        module_paths = {
            "/api/leads": "Leads", "/api/clients": "Clients", "/api/exhibitions": "Exhibitions",
            "/api/booths": "Booths & stalls", "/api/designs": "Design requests",
            "/api/quotations": "Quotations", "/api/invoices": "Invoices", "/api/payments": "Invoices",
            "/api/tasks": "Tasks & calendar", "/api/documents": "Documents",
            "/api/communications": "Communications", "/api/reports": "Reports & analytics",
        }
        module_name = next((name for prefix, name in module_paths.items() if path == prefix or path.startswith(prefix + "/")), None)
        if module_name:
            try:
                from app.database import SessionLocal
                from app.models import SystemSetting
                db = SessionLocal()
                try:
                    setting = db.query(SystemSetting).filter(SystemSetting.key == "modules.enabled").first()
                    enabled = json.loads(setting.value_json) if setting and setting.value_json else None
                finally:
                    db.close()
                if isinstance(enabled, list) and module_name not in enabled:
                    response = JSONResponse(status_code=503, content={"success": False, "message": f"{module_name} is disabled by the administrator", "detail": f"{module_name} is disabled by the administrator", "data": None, "error_details": None})
                    return await response(scope, receive, send)
            except (ValueError, TypeError, json.JSONDecodeError):
                pass
        host = (scope.get("server") or ("", 0))[0]
        enforce_https = os.getenv("ENFORCE_HTTPS", "false").lower() == "true"
        forwarded = request.headers.get("x-forwarded-proto")
        is_local = host in {"127.0.0.1", "localhost", "testserver"}
        if enforce_https and not is_local and scope.get("scheme") != "https" and forwarded != "https":
            response = JSONResponse(status_code=400, content={"success": False, "message": "HTTPS is required", "detail": "HTTPS is required", "data": None, "error_details": None})
            return await response(scope, receive, send)
        key = (scope.get("client") or ("unknown", 0))[0]
        if scope.get("path", "").startswith("/api/"):
            now = time.monotonic(); bucket = self.api_attempts[key]
            while bucket and now - bucket[0] > self.window: bucket.popleft()
            if len(bucket) >= self.api_limit:
                response = JSONResponse(status_code=429, content={"success": False, "message": "API rate limit exceeded", "detail": "API rate limit exceeded", "data": None, "error_details": None})
                return await response(scope, receive, send)
            bucket.append(now)
        if scope.get("path") == "/auth/login" and scope.get("method") == "POST":
            now = time.monotonic(); bucket = self.login_attempts[key]
            while bucket and now - bucket[0] > self.window: bucket.popleft()
            if len(bucket) >= self.limit:
                response = JSONResponse(status_code=429, content={"success": False, "message": "Too many login attempts. Try again shortly.", "detail": "Too many login attempts. Try again shortly.", "data": None, "error_details": None})
                return await response(scope, receive, send)
            bucket.append(now)

        result_status = 500
        async def secure_send(message):
            nonlocal result_status
            if message["type"] == "http.response.start":
                result_status = message["status"]
                headers = list(message.get("headers", []))
                headers.extend([
                    (b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"SAMEORIGIN"),
                    (b"referrer-policy", b"same-origin"),
                    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                    (b"content-security-policy", b"default-src 'self'; img-src 'self' data: blob:; frame-src 'self' blob:; style-src 'self' 'unsafe-inline'; script-src 'self'"),
                ])
                message["headers"] = headers
            await send(message)
        await self.app(scope, receive, secure_send)
        path = scope.get("path", "")
        method = scope.get("method", "GET")
        if method in {"POST", "PUT", "PATCH", "DELETE"} and path.startswith("/api/") and not path.startswith("/api/admin/"):
            try:
                from app.audit import record_audit
                from app.database import SessionLocal
                from app.models import User
                from app.utils import decode_token
                auth = request.headers.get("authorization", "")
                payload = decode_token(auth[7:]) if auth.lower().startswith("bearer ") else None
                db = SessionLocal()
                try:
                    user = db.query(User).filter(User.id == int(payload["sub"])).first() if payload and payload.get("sub") else None
                    module, action = _audit_event_name(method, path)
                    record_audit(db, module=module, action=action, user=user, request=request, new_value={"path": path}, status="Success" if result_status < 400 else "Failed")
                    db.commit()
                finally: db.close()
            except Exception:
                # Audit persistence must not turn a completed business request into
                # a failure; database health monitoring surfaces logging outages.
                pass
