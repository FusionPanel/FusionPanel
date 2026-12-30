from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone, translation

from .models import PanelUser


class FoundationTests(TestCase):
    def test_panel_identity(self):
        self.assertIs(get_user_model(), PanelUser)
        user = PanelUser.objects.create_user("customer")
        self.assertFalse(user.has_usable_password())
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertTrue(timezone.is_aware(user.date_joined))

    def test_api_requires_session(self):
        self.assertEqual(self.client.get("/api/v1/").status_code, 403)
        self.client.force_login(PanelUser.objects.create_user("operator"))
        self.assertEqual(self.client.get("/api/v1/").json(), {"version": "v1"})
        self.assertEqual(self.client.post("/api/v1/").status_code, 405)

    def test_language_cookie_and_direction(self):
        for language, rtl in [("fa", True), ("en", False)]:
            self.client.post("/i18n/setlang/", {"language": language, "next": "/"})
            response = self.client.get("/api/v1/")
            self.assertEqual(response.headers["Content-Language"], language)
            self.assertEqual(translation.get_language_bidi(), rtl)


class BrowserTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = PanelUser.objects.create_superuser(
            "operator", password="test-password-only"
        )
        cls.customer = PanelUser.objects.create_user(
            "customer", password="test-password-only"
        )

    def test_dashboard_requires_operator(self):
        self.assertRedirects(self.client.get("/"), "/login/?next=/")
        response = self.client.post("/login/", {
            "username": "customer", "password": "test-password-only",
        })
        self.assertContains(response, "Invalid username or password.")
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_session_and_logout(self):
        response = self.client.post("/login/", {
            "username": "operator", "password": "test-password-only",
        }, secure=True)
        self.assertRedirects(response, "/")
        self.assertTrue(response.cookies["sessionid"]["secure"])
        self.assertContains(self.client.get("/"), "Connected")
        self.assertEqual(self.client.get("/logout/").status_code, 405)
        self.client.post("/logout/")
        self.assertEqual(self.client.get("/").status_code, 302)

    def test_persian(self):
        self.client.post("/i18n/setlang/", {"language": "fa", "next": "/"})
        response = self.client.get("/login/")
        self.assertContains(response, 'dir="rtl"')
        self.assertContains(response, "ورود")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get("/"), "نمای کلی")


class BootstrapTests(TestCase):
    def create_admin(self, password):
        from io import StringIO
        from unittest.mock import patch

        from django.core.management import call_command

        with patch("sys.stdin", StringIO(f"operator\n{password}\n")):
            call_command("bootstrap_admin")

    def test_first_admin_only(self):
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            self.create_admin("password")
        self.create_admin("Example-test-phrase-444!")
        user = PanelUser.objects.get()
        self.assertTrue(user.is_superuser and user.is_staff)
        self.assertTrue(user.check_password("Example-test-phrase-444!"))
        with self.assertRaises(CommandError):
            self.create_admin("Replacement-only-555!")
