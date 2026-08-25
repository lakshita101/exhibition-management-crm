import json
import re

from sqlalchemy.orm import Session

from app.models import SystemSetting


def get_plain_setting(db: Session, key: str, default=None):
    item=db.query(SystemSetting).filter(SystemSetting.key==key,SystemSetting.is_sensitive.is_(False)).first()
    if not item or item.value_json is None:return default
    try:return json.loads(item.value_json)
    except (json.JSONDecodeError,TypeError):return item.value_json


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
