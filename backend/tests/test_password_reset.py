import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from starlette.requests import Request

from app import schemas, utils
from app.database import Base
from app.models import PasswordResetCode, Role, User, UserSession
from app.routers import auth


class FakeSmtp:
    sent = None
    def __init__(self, *_args, **_kwargs): pass
    def __enter__(self): return self
    def __exit__(self, *_args): return False
    def starttls(self): pass
    def login(self, *_args): pass
    def send_message(self, message): FakeSmtp.sent = message


def request():
    return Request({"type": "http", "method": "POST", "path": "/", "headers": [], "client": ("127.0.0.1", 1234)})


class PasswordResetTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine("sqlite:///:memory:")
        Base.metadata.create_all(engine)
        self.db = sessionmaker(bind=engine)()
        role = Role(name="Sales Executive")
        self.db.add(role); self.db.flush()
        self.user = User(name="Sales", email="sales@example.com", password_hash=utils.hash_password("OldPassword1!"), role_id=role.id)
        self.db.add(self.user); self.db.commit()

    def tearDown(self): self.db.close()

    def test_code_is_emailed_verified_and_single_use(self):
        with patch.object(auth, "smtp_settings", return_value={"host":"smtp.test","port":587,"username":None,"password":None,"sender":"crm@example.com","use_tls":True,"use_ssl":False}), \
             patch.object(auth.smtplib, "SMTP", FakeSmtp), patch.object(auth.secrets, "randbelow", return_value=123456):
            result = auth.forgot_password(schemas.ForgotPasswordRequest(email=self.user.email), request(), self.db)
        self.assertIn("verification code", result["message"])
        self.assertIn("123456", FakeSmtp.sent.get_body(preferencelist=("plain",)).get_content())
        verified = auth.verify_reset_code(schemas.VerifyResetCodeRequest(email=self.user.email, code="123456"), self.db)
        with self.assertRaises(HTTPException):
            auth.verify_reset_code(schemas.VerifyResetCodeRequest(email=self.user.email, code="123456"), self.db)
        auth.reset_password(schemas.ResetPasswordRequest(token=verified["reset_token"], new_password="NewPassword1!"), request(), self.db)
        self.assertTrue(utils.verify_password("NewPassword1!", self.user.password_hash))
        with self.assertRaises(HTTPException):
            auth.reset_password(schemas.ResetPasswordRequest(token=verified["reset_token"], new_password="AnotherPassword1!"), request(), self.db)
        reset = self.db.query(PasswordResetCode).one()
        self.assertIsNotNone(reset.used_at)

    def test_wrong_code_is_rejected(self):
        with patch.object(auth, "smtp_settings", return_value={"host":"smtp.test","port":587,"username":None,"password":None,"sender":"crm@example.com","use_tls":False,"use_ssl":False}), \
             patch.object(auth.smtplib, "SMTP", FakeSmtp), patch.object(auth.secrets, "randbelow", return_value=654321):
            auth.forgot_password(schemas.ForgotPasswordRequest(email=self.user.email), request(), self.db)
        with self.assertRaises(HTTPException) as invalid:
            auth.verify_reset_code(schemas.VerifyResetCodeRequest(email=self.user.email, code="000000"), self.db)
        self.assertEqual(invalid.exception.status_code, 400)

    def test_expired_code_is_rejected(self):
        with patch.object(auth, "smtp_settings", return_value={"host":"smtp.test","port":587,"username":None,"password":None,"sender":"crm@example.com","use_tls":False,"use_ssl":False}), \
             patch.object(auth.smtplib, "SMTP", FakeSmtp), patch.object(auth.secrets, "randbelow", return_value=111222):
            auth.forgot_password(schemas.ForgotPasswordRequest(email=self.user.email), request(), self.db)
        reset = self.db.query(PasswordResetCode).one()
        reset.expires_at = datetime.utcnow() - timedelta(seconds=1)
        self.db.commit()
        with self.assertRaises(HTTPException) as expired:
            auth.verify_reset_code(schemas.VerifyResetCodeRequest(email=self.user.email, code="111222"), self.db)
        self.assertEqual(expired.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
