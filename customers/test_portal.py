import uuid
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.hashers import check_password, make_password
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts.models import PanelUser
from vpn.status import State

from .access import initial_password
from .models import GIB, Customer, Device
from .portal import COOKIE


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class PortalTests(TestCase):
    def setUp(self):
        self.admin = Client()
        self.admin.force_login(PanelUser.objects.create_superuser("operator"))
        self.a = Customer.objects.create(
            username="alex",
            notes="private notes",
            vpn_password=make_password("other_pwd"),
            openvpn=True,
            quota_gib=5,
            uploaded=GIB,
            downloaded=GIB,
        )
        self.b = Customer.objects.create(username="other", trusttunnel=True)
        self.device = Device.objects.create(customer=self.a, name="My phone")
        self.foreign = Device.objects.create(customer=self.b, name="Private device")
        self.secret = initial_password(self.a.portal)
        self.page = f"/client/{self.a.portal.link}/"
        self.manage = f"/customers/{self.a.pk}/portal/"
        self.download = self.page + f"devices/{self.device.pk}/"
        self.enterContext(
            patch("customers.portal.snapshot", return_value={"openvpn_udp": State.RUNNING})
        )
        self.sign = self.enterContext(
            patch("customers.profiles.request_profile", return_value=b"client\n")
        )

    def login(self, browser=None):
        browser = browser or self.client
        response = browser.post(self.page, {"action": "login", "password": self.secret}, secure=True)
        self.assertEqual(response.status_code, 302)
        return response

    def test_first_password_only_once(self):
        response = self.admin.post(
            "/customers/new/", {"username": "bob", "openvpn": "on", "enabled": "on"}, secure=True
        )
        customer = Customer.objects.get(username="bob")
        password = response.context["initial_password"]
        self.assertEqual(customer.portal.link.version, 4)
        self.assertTrue(check_password(password, customer.portal.password))
        self.assertIn("no-store", response["Cache-Control"])
        self.assertContains(response, "Copy customer details")
        self.assertNotContains(self.admin.get(f"/customers/{customer.pk}/"), password)
        self.assertNotContains(self.admin.get("/api/v1/customers/"), password)
        self.assertNotContains(
            self.admin.get(f"/api/v1/customers/{customer.pk}/"), str(customer.portal.link)
        )

    def test_gate_and_cookie(self):
        page = self.client.get(self.page)
        self.assertContains(page, 'type="password"', count=1)
        self.assertNotContains(page, "alex")
        self.assertNotContains(page, "My phone")
        self.assertEqual(self.client.post(self.download, {"transport": "udp"}).status_code, 302)
        self.assertEqual(self.client.get(self.page + "code.png").status_code, 404)
        self.sign.assert_not_called()
        cookie = self.login().cookies[COOKIE]
        self.assertTrue(cookie["secure"] and cookie["httponly"])
        page = self.client.get(self.page)
        self.assertContains(page, "My phone")
        self.assertEqual(page.context["remaining"], 3 * GIB)
        self.assertContains(page, "play.google.com")
        self.assertNotContains(page, "private notes")
        self.assertNotContains(page, self.a.vpn_password)
        self.assertNotContains(page, "Private device")
        self.assertNotContains(page, 'value="tcp"')
        self.assertEqual(self.client.get("/api/v1/customers/").status_code, 403)
        self.assertEqual(self.client.get("/customers/").status_code, 302)
        self.assertEqual(self.client.post(self.manage, {"action": "reset"}).status_code, 302)
        self.assertEqual(self.client.post(self.page, {"action": "logout"}).status_code, 302)
        self.assertNotContains(self.client.get(self.page), "My phone")

    def test_scope(self):
        self.login()
        self.assertNotContains(self.client.get(f"/client/{self.b.portal.link}/"), "Private device")
        self.assertEqual(
            self.client.post(
                self.page + f"devices/{self.foreign.pk}/", {"transport": "udp"}
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get(self.page + "code.png", {"device": self.foreign.pk}).status_code, 404
        )
        self.sign.assert_not_called()
        qr = self.client.get(self.page + "code.png", {"device": self.device.pk})
        self.assertEqual(qr["Content-Type"], "image/png")
        self.assertTrue(qr.content.startswith(b"\x89PNG"))
        response = self.client.post(self.download, {"transport": "udp"})
        self.assertEqual(response.content, b"client\n")
        self.assertIn("no-store", response["Cache-Control"])
        self.device.refresh_from_db()
        self.assertTrue(self.device.certificate)

    def test_expired_access(self):
        self.a.expires_at = timezone.now() - timedelta(days=1)
        self.a.save()
        self.login()
        self.assertContains(self.client.get(self.page), "Expired")
        self.assertEqual(self.client.post(self.download, {"transport": "udp"}).status_code, 400)
        self.sign.assert_not_called()

    def test_rotate_and_reset(self):
        self.login()
        self.admin.post(self.manage, {"action": "rotate"})
        self.assertEqual(self.client.get(self.page).status_code, 404)
        self.a.portal.refresh_from_db()
        self.page = f"/client/{self.a.portal.link}/"
        self.assertNotContains(self.client.get(self.page), "My phone")
        self.login()
        reset = self.admin.post(self.manage, {"action": "reset"})
        self.assertNotContains(self.client.get(self.page), "My phone")
        self.assertEqual(
            self.client.post(self.page, {"action": "login", "password": self.secret}).status_code, 403
        )
        self.secret = reset.context["initial_password"]
        self.login()
        self.a.refresh_from_db()
        self.assertTrue(check_password("other_pwd", self.a.vpn_password))

    def test_change(self):
        other = Client()
        self.login(other)
        self.login()
        new = uuid.uuid4().hex
        result = self.client.post(
            self.page, {"action": "change", "password": self.secret, "new": new, "confirm": new}
        )
        self.assertEqual(result.status_code, 302)
        self.assertNotContains(other.get(self.page), "My phone")
        self.assertContains(self.client.get(self.page), "My phone")
        self.secret = new
        self.login(other)

    def test_throttle_and_csrf(self):
        self.assertEqual(
            Client(enforce_csrf_checks=True)
            .post(self.page, {"action": "login", "password": self.secret})
            .status_code,
            403,
        )
        for _ in range(5):
            self.assertEqual(
                self.client.post(self.page, {"action": "login", "password": "bad"}).status_code, 403
            )
        self.assertEqual(
            self.client.post(self.page, {"action": "login", "password": self.secret}).status_code, 429
        )
        self.a.portal.window = timezone.now() - timedelta(minutes=6)
        self.a.portal.save(update_fields=["window"])
        self.login()
        self.client.cookies["django_language"] = "fa"
        self.assertContains(self.client.get(self.page), "ترافیک باقی‌مانده")
