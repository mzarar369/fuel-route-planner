"""Settings and entry points. Settings are executed afresh with a chosen environment."""

import os
import runpy
from unittest.mock import patch

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase

BASE = settings.BASE_DIR


def load_settings(**environment):
    with (
        patch.dict(os.environ, environment, clear=True),
        patch("dotenv.load_dotenv"),  # ignore the developer's own .env
    ):
        return runpy.run_path(str(BASE / "config" / "settings.py"))


class SettingsTests(SimpleTestCase):
    def test_refuses_to_start_without_a_secret_key(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "DJANGO_SECRET_KEY"):
            load_settings()

    def test_is_secure_by_default(self):
        loaded = load_settings(DJANGO_SECRET_KEY="x")
        self.assertFalse(loaded["DEBUG"])
        self.assertTrue(loaded["SECURE_SSL_REDIRECT"])
        self.assertGreater(loaded["SECURE_HSTS_SECONDS"], 0)
        # Without a declared proxy, forwarded headers must not be believed.
        self.assertNotIn("SECURE_PROXY_SSL_HEADER", loaded)
        self.assertEqual(loaded["REST_FRAMEWORK"]["NUM_PROXIES"], 0)

    def test_a_declared_proxy_is_trusted(self):
        loaded = load_settings(DJANGO_SECRET_KEY="x", DJANGO_TRUSTED_PROXIES="1")
        self.assertEqual(loaded["SECURE_PROXY_SSL_HEADER"], ("HTTP_X_FORWARDED_PROTO", "https"))
        self.assertEqual(loaded["REST_FRAMEWORK"]["NUM_PROXIES"], 1)

    def test_development(self):
        loaded = load_settings(DJANGO_SECRET_KEY="x", DJANGO_DEBUG="true")
        self.assertTrue(loaded["DEBUG"])
        self.assertNotIn("SECURE_SSL_REDIRECT", loaded)
        self.assertIn("locmem", loaded["CACHES"]["default"]["BACKEND"])

    def test_services_come_from_the_environment(self):
        loaded = load_settings(
            DJANGO_SECRET_KEY="x",
            DJANGO_ALLOWED_HOSTS="a.example, b.example",
            DATABASE_URL="postgres://u:p@db:5432/fuel",
            REDIS_URL="redis://cache:6379/0",
        )
        self.assertEqual(loaded["ALLOWED_HOSTS"], ["a.example", "b.example"])
        self.assertIn("postgresql", loaded["DATABASES"]["default"]["ENGINE"])
        self.assertEqual(loaded["CACHES"]["default"]["LOCATION"], "redis://cache:6379/0")


class EntryPointTests(SimpleTestCase):
    @patch("django.core.management.execute_from_command_line")
    def test_manage_py(self, execute):
        runpy.run_path(str(BASE / "manage.py"), run_name="__main__")
        execute.assert_called_once()
        runpy.run_path(str(BASE / "manage.py"), run_name="manage")
        execute.assert_called_once()

    def test_wsgi(self):
        self.assertTrue(callable(runpy.run_path(str(BASE / "config" / "wsgi.py"))["application"]))

    def test_https_behind_a_proxy_does_not_loop(self):
        proxy = {
            "SECURE_SSL_REDIRECT": True,
            "SECURE_PROXY_SSL_HEADER": ("HTTP_X_FORWARDED_PROTO", "https"),
        }
        with self.settings(**proxy):
            secure = self.client.get("/api/v1/route/", headers={"x-forwarded-proto": "https"})
            plain = self.client.get("/api/v1/route/")
        self.assertEqual((secure.status_code, plain.status_code), (400, 301))
