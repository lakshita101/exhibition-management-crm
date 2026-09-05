import os
import unittest
from unittest.mock import patch

from app.config import external_action_url


class PublicActionUrlTests(unittest.TestCase):
    def test_public_https_origin_is_used(self):
        with patch.dict(os.environ, {"PUBLIC_APP_URL": "https://staging.crm.example.com/"}):
            self.assertEqual(
                external_action_url("api/design-review/token"),
                "https://staging.crm.example.com/api/design-review/token",
            )

    def test_localhost_is_supported_for_local_email_testing(self):
        with patch("app.config.APP_ENV", "development"), patch.dict(os.environ, {"PUBLIC_APP_URL": "http://localhost:8000"}):
            self.assertEqual(
                external_action_url("api/design-review/token"),
                "http://localhost:8000/api/design-review/token",
            )

    def test_render_hostname_corrects_misspelled_onrender_public_url(self):
        with patch("app.config.APP_ENV", "production"), patch.dict(os.environ, {
            "PUBLIC_APP_URL": "https://globesctive-pro-login-page.onrender.com",
            "RENDER_EXTERNAL_HOSTNAME": "globlesective-pro-login-page.onrender.com",
        }):
            self.assertEqual(
                external_action_url("api/quotation-response/token"),
                "https://globlesective-pro-login-page.onrender.com/api/quotation-response/token",
            )

    def test_render_hostname_does_not_override_custom_domain(self):
        with patch("app.config.APP_ENV", "production"), patch.dict(os.environ, {
            "PUBLIC_APP_URL": "https://crm.company.com",
            "RENDER_EXTERNAL_HOSTNAME": "globlesective-pro-login-page.onrender.com",
        }):
            self.assertEqual(
                external_action_url("api/quotation-response/token"),
                "https://crm.company.com/api/quotation-response/token",
            )

    def test_non_public_origins_are_rejected_outside_development(self):
        for base in (
            "http://localhost:8000",
            "http://127.0.0.1:8000",
            "https://localhost",
            "https://127.0.0.1",
            "https://[::1]",
            "https://192.168.1.10",
            "https://10.0.0.4",
            "https://crm.local",
            "https://crm.internal",
            "https://crm.example",
            "https://temporary.trycloudflare.com",
            "https://temporary.ngrok-free.app",
        ):
            with self.subTest(base=base), patch("app.config.APP_ENV", "production"), patch.dict(os.environ, {"PUBLIC_APP_URL": base}):
                with self.assertRaisesRegex(RuntimeError, "PUBLIC_APP_URL"):
                    external_action_url("api/quotation-response/token")

    def test_missing_public_origin_is_never_sent_to_clients(self):
        with patch("app.config.APP_ENV", "production"), patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "PUBLIC_APP_URL"):
                external_action_url("api/design-review/token")

    def test_non_origin_values_are_rejected(self):
        for base in (
            "https://crm.company.com/client/path",
            "https://crm.company.com?next=client",
            "https://user:password@crm.company.com",
        ):
            with self.subTest(base=base), patch.dict(os.environ, {"PUBLIC_APP_URL": base}):
                with self.assertRaisesRegex(RuntimeError, "PUBLIC_APP_URL"):
                    external_action_url("api/design-review/token")


if __name__ == "__main__": unittest.main()
