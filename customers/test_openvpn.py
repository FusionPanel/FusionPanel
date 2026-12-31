import uuid
from unittest.mock import Mock, patch

from django.core.cache import cache
from django.test import TestCase, override_settings

from accounts.models import PanelUser

from .models import GIB, Audit, Customer, Device, Session
from .openvpn import Monitor


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class OpenVPNTests(TestCase):
    def setUp(self):
        self.operator = PanelUser.objects.create_superuser("operator")
        self.client.force_login(self.operator)
        self.user = Customer.objects.create(
            username="pat", duration=7, openvpn=True, quota_gib=1, connections=1
        )
        self.device = Device.objects.create(customer=self.user, name="Tablet", certificate=uuid.uuid4())
        self.url = f"/customers/{self.user.pk}/"
        self.profile = self.url + f"devices/{self.device.pk}/openvpn/"
        self.password = uuid.uuid4().hex
        self.client.post(self.url + "password/", {"password": self.password, "confirm": self.password})
        self.user.refresh_from_db()
        self.monitor = Monitor("udp", Mock())
        self.env = {
            "common_name": self.device.certificate.hex,
            "username": "pat",
            "password": self.password,
        }
        cache.clear()

    def test_credential_scoping(self):
        self.assertNotEqual(self.user.vpn_password, self.password)
        for field in ("common_name", "username", "password"):
            self.monitor.handle("CONNECT", 0, "1", {**self.env, field: "wrong"})
            self.monitor.conn.sendall.assert_called_with(b"client-deny 0 1 denied\n")
        self.assertFalse(Session.objects.exists())
        detail = self.client.get("/api/v1" + self.url)
        self.assertNotContains(detail, self.user.vpn_password)
        self.assertNotContains(detail, self.password)
        self.assertNotContains(detail, self.device.certificate.hex)

    def test_session_and_quota(self):
        self.monitor.handle("CONNECT", 1, "1", self.env)
        self.monitor.conn.sendall.assert_called_with(b"client-auth-nt 1 1\n")
        self.user.refresh_from_db()
        self.assertIsNone(self.user.first_use)
        self.monitor.handle("CONNECT", 2, "1", self.env)
        self.monitor.conn.sendall.assert_called_with(b"client-deny 2 1 denied\n")
        self.monitor.handle("ESTABLISHED", 1, None, {})
        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.first_use)
        self.monitor.line(f">BYTECOUNT_CLI:1,{GIB - 5},5")
        self.monitor.conn.sendall.assert_called_with(b"client-kill 1\n")
        self.monitor.handle("DISCONNECT", 1, None, {"bytes_received": str(GIB), "bytes_sent": "5"})
        self.assertIsNotNone(Session.objects.get().ended_at)
        self.user.refresh_from_db()
        self.assertEqual(self.user.uploaded, GIB)
        self.assertEqual(self.user.downloaded, 5)

    def test_rotation_and_revoke(self):
        self.monitor.handle("CONNECT", 1, "1", self.env)
        self.monitor.handle("ESTABLISHED", 1, None, {})
        with patch("customers.profiles.request_profile", return_value=b"client\n") as signer:
            response = self.client.post(self.profile, {"transport": "udp"})
            self.assertIn("no-store", response["Cache-Control"])
            self.assertIn("attachment", response["Content-Disposition"])
            self.device.refresh_from_db()
            signer.assert_called_once_with(self.device.certificate, "udp")
        self.monitor.inspect()
        self.monitor.conn.sendall.assert_called_with(b"client-kill 1\n")
        self.client.post(self.profile, {"transport": "revoke"})
        self.device.refresh_from_db()
        self.assertIsNone(self.device.certificate)
        self.assertEqual(Audit.objects.count(), 3)

    def test_outage_and_permissions(self):
        with patch("customers.profiles.request_profile", side_effect=OSError):
            self.assertContains(self.client.post(self.profile, {"transport": "tcp"}), "Could not create")
        self.device.refresh_from_db()
        self.assertEqual(self.device.certificate.hex, self.env["common_name"])
        self.assertEqual(self.client.get(self.profile).status_code, 405)
        self.client.force_login(PanelUser.objects.create_user("customer"))
        self.assertEqual(self.client.post(self.profile, {"transport": "revoke"}).status_code, 302)
