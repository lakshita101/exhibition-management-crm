import base64
import hashlib
import json
import os
import re

from cryptography.fernet import Fernet, InvalidToken

from sqlalchemy.orm import Session

from app.models import SystemSetting
from app.config import settings_encryption_secret
from app.email_transport import provider_endpoint, provider_name


def get_plain_setting(db: Session, key: str, default=None):
    item=db.query(SystemSetting).filter(SystemSetting.key==key,SystemSetting.is_sensitive.is_(False)).first()
    if not item or item.value_json is None:return default
    try:return json.loads(item.value_json)
    except (json.JSONDecodeError,TypeError):return item.value_json


def _settings_cipher():
    secret = settings_encryption_secret()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def get_runtime_setting(db: Session, key: str, default=None):
    """Read both public and encrypted Admin settings for runtime consumers."""
    item = db.query(SystemSetting).filter_by(key=key).first()
    if not item or item.value_json is None:
        return default
    raw = item.value_json
    if item.is_sensitive:
        try:
            if raw.startswith("fernet:"):
                raw = _settings_cipher().decrypt(raw.removeprefix("fernet:").encode()).decode()
            else:
                return default
        except (InvalidToken, ValueError, TypeError):
            return default
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return raw


def smtp_settings(db: Session):
    return {
        "host": provider_endpoint(provider_name()),
        "port": 443,
        "username": "oauth2",
        "password": os.getenv("EMAIL_API_ACCESS_TOKEN"),
        "sender": os.getenv("EMAIL_FROM_EMAIL") or os.getenv("SMTP_FROM_EMAIL"),
        "use_tls": False,
        "use_ssl": True,
    }


def whatsapp_settings(db: Session):
    return {
        "phone_id": get_runtime_setting(db, "whatsapp.phone_number_id", os.getenv("WHATSAPP_PHONE_NUMBER_ID")),
        "access_token": get_runtime_setting(db, "whatsapp.access_token", os.getenv("WHATSAPP_ACCESS_TOKEN")),
        "api_url": os.getenv("WHATSAPP_API_URL"),
        "graph_version": os.getenv("WHATSAPP_GRAPH_VERSION", "v25.0"),
        "default_country_code": os.getenv("WHATSAPP_DEFAULT_COUNTRY_CODE", ""),
        "template_name": get_runtime_setting(db, "whatsapp.template_name", os.getenv("WHATSAPP_TEMPLATE_NAME", "")),
        "template_language": get_runtime_setting(db, "whatsapp.template_language", os.getenv("WHATSAPP_TEMPLATE_LANGUAGE", "en_US")),
        "template_include_body": get_runtime_setting(db, "whatsapp.template_include_body", os.getenv("WHATSAPP_TEMPLATE_INCLUDE_BODY", "false").lower() == "true"),
    }


def validate_password(db: Session, password: str):
    policy=get_plain_setting(db,'security.password_policy',{}) or {}
    minimum=max(8,int(policy.get('minimum_length',8)))
    problems=[]
    if len(password)<minimum:problems.append(f'at least {minimum} characters')
    if policy.get('require_uppercase',True) and not re.search(r'[A-Z]',password):problems.append('an uppercase letter')
    if policy.get('require_number',True) and not re.search(r'\d',password):problems.append('a number')
    if policy.get('require_special',True) and not re.search(r'[^A-Za-z0-9]',password):problems.append('a special character')
    if problems:raise ValueError('Password must include '+', '.join(problems))
    return password
