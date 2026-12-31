import contextlib
import io
import ipaddress
import json
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from deploy import protocols as vpn


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        output = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(output))
        self.output = output
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(vpn, "ROOT", Path(tmp)))
        self.enterContext(
            patch.object(vpn, "output", side_effect=lambda *args: "[]" if args[0] == "ip" else "")
        )

    def wizard(self, name, *answers):
        with patch("builtins.input", side_effect=answers):
            return vpn.wizard(name)

    def test_both_and_dns_pair(self):
        config = self.wizard("OpenVPN", "", "", "", "", "", "2")
        udp, tcp = config["listeners"]
        self.assertEqual((udp["port"], tcp["port"]), (1194, 1194))
        self.assertNotEqual(udp["subnet"], tcp["subnet"])
        self.assertEqual(config["servers"], ["1.1.1.2", "1.0.0.2"])
        self.assertEqual(vpn.units(config), ["openvpn-server@fp-udp", "openvpn-server@fp-tcp"])
        for item in config["listeners"]:
            text = vpn.openvpn_config(item, Path("/test"), config["servers"])
            self.assertIn("verify-client-cert require", text)
            self.assertIn("management-client-auth", text)
            self.assertIn("ov_network.py", text)
            self.assertNotIn("/usr/bin/false", text)
            self.assertIn("dhcp-option DNS 1.0.0.2", text)

    def test_udp_custom_dns(self):
        config = self.wizard("OpenVPN", "1", "0x12", "1200", "10.12.0.0/23", "14", "bad", "8.8.8.8", "")
        self.assertEqual(
            config["listeners"], [{"transport": "udp", "port": 1200, "subnet": "10.12.0.0/23"}]
        )
        self.assertEqual(config["servers"], ["8.8.8.8"])

    def test_tcp_only(self):
        config = self.wizard("OpenVPN", "2", "443", "10.9.2.0/24", "1")
        self.assertEqual(config["listeners"][0]["transport"], "tcp")
        self.assertEqual(len(config["listeners"]), 1)

    def test_reject_conflicts(self):
        with patch.object(vpn, "networks", return_value=[ipaddress.ip_network("10.8.0.0/16")]):
            config = self.wizard("OpenVPN", "3", "", "", "", "10.9.0.0/24", "10.33.0.0/24", "1")
        self.assertEqual([i["subnet"] for i in config["listeners"]], ["10.9.0.0/24", "10.33.0.0/24"])
        with patch.object(vpn, "output", return_value="LISTEN"):
            self.assertFalse(vpn.available_port(80, ["tcp"]))

    def test_profile_catalog(self):
        self.assertEqual(len(vpn.PROFILES), 13)
        for profile in vpn.PROFILES:
            self.assertEqual(len(set(profile.ipv4)), 2)
            for address in profile.ipv4 + profile.ipv6:
                ipaddress.ip_address(address)

    def test_awg(self):
        config = self.wizard("AmneziaWG", "", "", "", "", "9")
        self.assertEqual(config["listeners"][0]["port"], 51820)
        self.assertEqual(config["profile"], "AdGuard Default")

    def test_trust(self):
        config = self.wizard("TrustTunnel", "", "", "", "")
        self.assertEqual(config["certificate"], "Self-signed")
        self.assertEqual(len(config["listeners"]), 2)
        parsed = tomllib.loads(vpn.trust_config(4443, "/run/test"))
        self.assertFalse(parsed["allow_private_network_connections"])
        self.assertEqual(parsed["listen_address"], "0.0.0.0:4443")

    def test_back_is_nonmutating(self):
        with patch("builtins.input", return_value="0"), patch.object(vpn, "install") as install:
            with self.assertRaises(vpn.Back):
                vpn.menu("2")
            install.assert_not_called()

    def test_menu_tracks_independent_state(self):
        folder = vpn.ROOT / "OpenVPN"
        folder.mkdir()
        (folder / "settings.json").write_text(json.dumps({"name": "OpenVPN", "listeners": []}))
        vpn.menu("options")
        self.assertIn("Manage OpenVPN", self.output.getvalue())
        self.assertIn("Install TrustTunnel", self.output.getvalue())

    def test_service_removal_is_opt_in_without_backup(self):
        config = self.wizard("OpenVPN", "1", "", "", "1")
        folder = vpn.ROOT / "OpenVPN"
        folder.mkdir()
        path = vpn.ROOT / "fp-udp.conf"
        path.touch()
        run = self.enterContext(patch.object(vpn, "run"))
        archive = self.enterContext(patch.object(vpn, "archive"))
        self.enterContext(patch.object(vpn, "files", return_value=[path]))
        with patch("builtins.input", side_effect=["8", ""]):
            vpn.manage(config)
        run.assert_not_called()
        self.assertTrue(folder.exists() and path.exists())
        with patch("builtins.input", side_effect=["8", "y"]):
            vpn.manage(config)
        self.assertFalse(folder.exists() or path.exists())
        archive.assert_not_called()
