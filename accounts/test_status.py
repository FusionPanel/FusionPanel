from unittest.mock import patch

from django.test import TestCase

from vpn.status import State

from .models import PanelUser


class ServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = PanelUser.objects.create_superuser("admin")
        cls.other = PanelUser.objects.create_user("other", is_staff=True)

    def setUp(self):
        self.snapshot = self.enterContext(patch("accounts.views.snapshot"))
        self.snapshot.return_value = {
            "openvpn_udp": State.RUNNING,
            "openvpn_tcp": State.FAILED,
            "amneziawg": State.INACTIVE,
            "trusttunnel": State.UNKNOWN,
        }

    def test_permissions(self):
        self.assertEqual(self.client.get("/api/v1/services/").status_code, 403)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get("/api/v1/services/").status_code, 403)
        self.assertEqual(self.client.get("/").status_code, 302)
        self.snapshot.assert_not_called()

    def test_operator(self):
        self.client.force_login(self.admin)
        response = self.client.get("/api/v1/services/")
        self.assertEqual(response.json()["services"]["openvpn_tcp"], "failed")
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(self.client.post("/api/v1/services/").status_code, 405)
        self.assertContains(self.client.get("/"), "OpenVPN · UDP")
        self.client.cookies["django_language"] = "fa"
        page = self.client.get("/")
        self.assertContains(page, "در حال اجرا")
        self.assertContains(page, 'dir="rtl"')

    def test_outage(self):
        self.client.force_login(self.admin)
        self.snapshot.return_value = None
        page = self.client.get("/")
        self.assertContains(page, "Status unavailable")
        self.assertNotContains(page, "Inactive")
        self.assertEqual(self.client.get("/api/v1/services/").status_code, 503)
