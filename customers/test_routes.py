from unittest.mock import patch

from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from accounts.models import PanelUser
from vpn.addresses import advertise_openvpn
from vpn.status import State

from .access import initial_password
from .models import AccessPoint, Customer, Device
from .openvpn import authenticate


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class RouteTests(TestCase):
    def setUp(self):
        self.admin = Client()
        self.admin.force_login(PanelUser.objects.create_superuser("owner"))
        self.user = Customer.objects.create(
            username="alex", openvpn=True, vpn_password=make_password("secret")
        )
        self.device = Device.objects.create(customer=self.user, name="Phone")
        self.detail = f"/customers/{self.user.pk}/"
        self.profile = self.detail + f"devices/{self.device.pk}/openvpn/"
        self.page = f"/client/{self.user.portal.link}/"
        self.file = self.page + f"devices/{self.device.pk}/"
        self.data = {
            "endpoint": "openvpn_tcp",
            "mode": "only",
            "name": "Tehran",
            "host": "iran.example.com",
            "port": 443,
            "preferred": "on",
        }
        self.direct = AccessPoint.objects.get(endpoint="openvpn_tcp")
        self.original = b"client\nremote kharej.example.com 1194\nverify-x509-name vpn name\n"
        self.sign = self.enterContext(
            patch("customers.profiles.request_profile", return_value=self.original)
        )
        self.enterContext(
            patch(
                "customers.portal.snapshot",
                return_value={"openvpn_tcp": State.RUNNING, "openvpn_udp": State.RUNNING},
            )
        )

    def add(self, **kwargs):
        self.assertEqual(self.admin.post("/connections/", self.data | kwargs).status_code, 302)
        return AccessPoint.objects.get(name="Tehran")

    def test_iran_only(self):
        point = self.add()
        self.assertContains(self.admin.get("/connections/"), "iran.example.com")
        self.assertContains(self.admin.get(self.detail), "Tehran")
        self.client.post(
            self.page, {"action": "login", "password": initial_password(self.user.portal)}, secure=True
        )
        page = self.client.get(self.page, secure=True)
        self.assertContains(page, "Tehran")
        self.assertNotContains(page, 'value="udp"')
        self.assertNotContains(page, str(self.direct.pk))
        for kind, pk in [("tcp", self.direct.pk), ("udp", point.pk), ("tcp", "bad")]:
            self.assertEqual(
                self.client.post(self.file, {"transport": kind, "point": pk}, secure=True).status_code,
                400,
            )
        self.sign.assert_not_called()
        response = self.client.post(self.file, {"transport": "tcp"}, secure=True)
        self.assertEqual(
            response.content, self.original.replace(b"kharej.example.com 1194", b"iran.example.com 443")
        )
        self.admin.post(f"/connections/{point.pk}/change/", {"action": "disable"})
        for data in [{"transport": "tcp"}, {"transport": "tcp", "point": point.pk}]:
            self.assertEqual(self.client.post(self.file, data, secure=True).status_code, 400)
        self.sign.assert_called_once()

    def test_parallel_and_revoke(self):
        point = self.add(mode="both", host="192.0.2.10")

        def issue(route):
            payload = self.admin.post(self.profile, {"transport": "tcp", "point": route.pk}).content
            self.assertIn(
                b"remote 192.0.2.10 443" if route.tunnel else b"remote kharej.example.com 1194", payload
            )
            self.device.refresh_from_db()
            return {"common_name": self.device.certificate.hex, "username": "alex", "password": "secret"}

        direct = issue(self.direct)
        tunnel = issue(point)
        self.assertIsNotNone(authenticate(direct))
        self.assertIsNotNone(authenticate(tunnel))
        cache.clear()
        replacement = issue(point)
        self.assertIsNone(authenticate(tunnel))
        self.assertIsNotNone(authenticate(direct))
        self.admin.post(self.profile, {"transport": "revoke"})
        self.assertIsNone(authenticate(direct))
        self.assertIsNone(authenticate(replacement))

    def test_validation(self):
        self.assertEqual(self.client.post("/connections/", self.data).status_code, 302)
        for values in [
            {"host": "bad\nremote example.com"},
            {"host": "https://example.org"},
            {"port": 65536},
        ]:
            self.assertEqual(self.admin.post("/connections/", self.data | values).status_code, 200)
        self.assertFalse(AccessPoint.objects.filter(tunnel=True).exists())
        for payload in [b"client\n", self.original + b" remote bad.example 1194\n"]:
            with self.assertRaises(ValueError):
                advertise_openvpn(payload, "iran.example.com", 443)

    def test_udp_edit_and_default(self):
        point = self.add(endpoint="openvpn_udp", mode="both", preferred="")
        direct = AccessPoint.objects.get(endpoint="openvpn_udp", automatic=True)
        self.assertTrue(direct.preferred)
        self.admin.post(f"/connections/{point.pk}/change/", {"action": "default"})
        point.refresh_from_db()
        self.assertTrue(point.preferred)
        data = self.data | {"mode": "both", "host": "203.0.113.5", "port": 2200}
        self.assertEqual(self.admin.post(f"/connections/{point.pk}/edit/", data).status_code, 302)
        result = self.admin.post(self.profile, {"transport": "udp"})
        self.assertIn(b"remote 203.0.113.5 2200", result.content)
        self.assertNotIn(b"kharej", result.content)
