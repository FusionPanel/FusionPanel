import base64
import configparser
import json
import os
import tempfile
import tomllib
import uuid
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from django.test import Client, TestCase, override_settings

from accounts.models import PanelUser
from vpn.status import State

from .access import initial_password
from .management.commands.access_snapshot import snapshot
from .models import GIB, AccessPoint, Customer, Device, Peer


@override_settings(PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class ConfigTests(TestCase):
    def setUp(self):
        self.admin = Client()
        self.admin.force_login(PanelUser.objects.create_superuser("operator"))
        self.user = Customer.objects.create(
            username="alex", amneziawg=True, trusttunnel=True, duration=3, quota_gib=1
        )
        self.device = Device.objects.create(customer=self.user, name="Phone")
        self.page = f"/client/{self.user.portal.link}/"
        self.url = self.page + f"devices/{self.device.pk}/"
        self.client.post(
            self.page, {"action": "login", "password": initial_password(self.user.portal)}, secure=True
        )
        self.states = {"trusttunnel": State.RUNNING, "amneziawg": State.RUNNING}
        self.enterContext(patch("customers.portal.snapshot", return_value=self.states))
        self.enterContext(patch.dict(os.environ, FUSION_DOMAIN="vpn.example.com"))
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "public.json"
        path.write_text(
            json.dumps(
                {
                    "amneziawg": {
                        "port": 51820,
                        "subnet": "10.7.0.0/24",
                        "servers": ["1.1.1.1"],
                        "mtu": 1420,
                        "obfuscation": {"Jc": 4},
                        "public_key": "server",
                    },
                    "trusttunnel": {
                        "port": 4443,
                        "domain": "vpn.example.com",
                        "template": 'hostname = "vpn.example.com"\nupstream_protocol = "http2"\ndns_upstreams = []\naddresses = ["127.0.0.1:4443"]\nusername = "sample"\npassword = "sample"\nskip_verification = false\n',
                    },
                }
            )
        )
        self.enterContext(patch("customers.configs.PUBLIC", path))
        self.awg = AccessPoint.objects.get(endpoint="amneziawg")
        self.tt = AccessPoint.objects.get(endpoint="trusttunnel")
        self.pw = 'test-secret-"\\abc'

    def password(self):
        self.assertEqual(
            self.admin.post(
                f"/customers/{self.user.pk}/password/", {"password": self.pw, "confirm": self.pw}
            ).status_code,
            302,
        )
        self.user.refresh_from_db()

    def fetch(self, point, url=None):
        return self.client.post(
            url or self.url, {"protocol": point.endpoint, "point": point.pk}, secure=True
        )

    def test_awg(self):
        self.assertContains(self.client.get(self.page, secure=True), ".conf")
        result = self.fetch(self.awg)
        self.assertIn("no-store", result["Cache-Control"])
        config = configparser.ConfigParser()
        config.read_string(result.content.decode())
        self.assertEqual(config["Peer"]["Endpoint"], "vpn.example.com:51820")
        self.assertEqual(config["Interface"]["Address"], "10.7.0.2/32")
        peer = Peer.objects.get(device=self.device)
        raw = config["Interface"]["PrivateKey"]
        self.assertNotIn(raw, peer.private_key)
        public = (
            X25519PrivateKey.from_private_bytes(base64.b64decode(raw)).public_key().public_bytes_raw()
        )
        self.assertEqual(base64.b64decode(peer.public_key), public)
        other = Device.objects.create(customer=self.user, name="Laptop")
        self.assertIn(b"10.7.0.3/32", self.fetch(self.awg, self.page + f"devices/{other.pk}/").content)
        self.assertEqual(self.fetch(self.awg).content, result.content)
        data = {"amneziawg": {peer.public_key: [uuid.uuid4().hex, 100, 123, True]}}
        self.assertEqual(snapshot(data)["peers"][peer.public_key], 2)
        snapshot(data)
        self.user.refresh_from_db()
        self.assertEqual(self.user.uploaded, 100)
        self.assertIsNotNone(self.user.first_use)
        self.device.enabled = False
        self.device.save()
        self.assertNotIn(peer.public_key, snapshot(data)["peers"])
        self.assertEqual(self.fetch(self.awg).status_code, 400)

    def test_trust(self):
        self.assertEqual(self.fetch(self.tt).status_code, 400)
        self.password()
        self.assertNotIn(self.pw, self.user.tunnel_password)
        self.assertContains(self.client.get(self.page, secure=True), ".toml")
        route = AccessPoint.objects.create(
            endpoint="trusttunnel", host="iran.example.com", port=443, name="Iran"
        )
        result = tomllib.loads(self.fetch(route).content.decode())
        self.assertEqual(result["addresses"], ["iran.example.com:443"])
        self.assertEqual(result["hostname"], "vpn.example.com")
        self.assertFalse(result["skip_verification"])
        self.assertEqual(result["upstream_protocol"], "http2")
        self.assertEqual(result["dns_upstreams"], ["tls://1.1.1.1"])
        with patch.dict(os.environ, FUSION_SERVER_IPV4="8.8.8.8"):
            direct = tomllib.loads(self.fetch(self.tt).content.decode())
            self.assertEqual(direct["addresses"], ["8.8.8.8:4443"])
            self.assertEqual(direct["hostname"], "vpn.example.com")
            self.assertEqual(tomllib.loads(self.fetch(route).content.decode()), result)
        with patch.dict(os.environ, FUSION_SERVER_IPV4="10.0.0.1"):
            self.assertEqual(
                tomllib.loads(self.fetch(self.tt).content.decode())["addresses"],
                ["vpn.example.com:4443"],
            )
        self.assertEqual(result["password"], self.pw)
        self.assertEqual(snapshot({"trusttunnel": {}})["clients"], {"alex": self.pw})
        self.assertEqual(self.fetch(self.awg).status_code, 200)
        samples = {"amneziawg": {}, "trusttunnel": {"alex": [uuid.uuid4().hex, GIB, 0, True]}}
        self.assertEqual(snapshot(samples), {"peers": {}, "clients": {}})
        self.assertEqual(self.fetch(route).status_code, 400)

    def test_authorization(self):
        self.assertEqual(
            Client()
            .post(self.url, {"protocol": "amneziawg", "point": self.awg.pk}, secure=True)
            .status_code,
            302,
        )
        foreign = Device.objects.create(
            customer=Customer.objects.create(username="other", amneziawg=True), name="Phone"
        )
        self.assertEqual(self.fetch(self.awg, self.page + f"devices/{foreign.pk}/").status_code, 404)
        self.states["amneziawg"] = State.INACTIVE
        self.assertEqual(self.fetch(self.awg).status_code, 400)
        self.states["amneziawg"] = State.RUNNING
        self.user.amneziawg = False
        self.user.save()
        self.assertEqual(self.fetch(self.awg).status_code, 400)
        self.assertFalse(Peer.objects.exists())

    def test_import(self):
        self.password()
        with patch("customers.configs.deeplink", return_value="tt://?test"):
            data = {"protocol": "trusttunnel", "point": self.tt.pk, "format": "link"}
            page = self.client.post(self.url, data, secure=True)
            self.assertContains(page, "tt://?test")
            self.assertIn("no-store", page["Cache-Control"])
            data["format"] = "qr"
            image = self.client.post(self.url, data, secure=True)
            self.assertTrue(image.content.startswith(b"\x89PNG"))
            data.update(protocol="amneziawg", point=self.awg.pk)
            self.assertTrue(self.client.post(self.url, data, secure=True).content.startswith(b"\x89PNG"))
