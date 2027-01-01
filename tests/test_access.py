import base64
import ipaddress
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import call, patch

from deploy import access
from deploy.ov_network import rules


class AccessTests(unittest.TestCase):
    def test_registry(self):
        secret = 'hello-test-"\\123'
        self.assertEqual(
            tomllib.loads(access.registry({"alex": secret}))["client"][0]["password"], secret
        )
        with self.assertRaises(ValueError):
            access.registry({"bad\n[[client]]": secret})
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "TrustTunnel").mkdir()
            (folder / "TrustTunnel/settings.json").touch()
            with (
                patch.multiple(access, RUN=folder, ROOT=folder, CLIENTS=folder / "credentials.toml"),
                patch.object(access, "run") as run,
            ):
                access.write(access.CLIENTS, access.deny())
                access.credentials({})
                run.assert_not_called()
                access.credentials({"alex": secret})
                access.credentials({"alex": secret})
                run.assert_called_once_with("systemctl", "try-restart", access.TT)
                self.assertEqual(access.CLIENTS.stat().st_mode & 0o777, 0o600)
                access.credentials({})
                self.assertEqual(run.call_count, 2)
                self.assertNotIn("alex", access.CLIENTS.read_text())

    def test_peers(self):
        net = ipaddress.IPv4Network("10.7.0.0/24")
        a, b, c = [base64.b64encode(bytes([i]) * 32).decode() for i in (1, 2, 3)]
        with patch.object(access, "run") as run:
            access.apply_peers(net, {a: "10.7.0.2/32", b: "10.7.0.3/32"}, {a: 2, c: 3})
            self.assertEqual(
                run.call_args_list,
                [
                    call(access.AWG, "set", "fpawg", "peer", b, "remove"),
                    call(access.AWG, "set", "fpawg", "peer", c, "allowed-ips", "10.7.0.3/32"),
                ],
            )
            with self.assertRaises(ValueError):
                access.apply_peers(net, {}, {"not a key": 2})
        text = rules({"uplink": "eth0", "forwarding": 0, "tunnels": {"fpawg": str(net)}})
        self.assertIn('iifname "fpawg" drop', text)
        self.assertIn("10.7.0.0/24 masquerade", text)
