import json
import os
import socket
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

from deploy.ov_network import rules
from vpn.addresses import advertise_openvpn
from vpn.issuer import issue, serve


class ProfileTests(unittest.TestCase):
    def test_issue(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        subprocess.run(
            [
                "openssl",
                "req",
                "-newkey",
                "ec",
                "-pkeyopt",
                "ec_paramgen_curve:P-256",
                "-nodes",
                "-x509",
                "-subj",
                "/CN=Test CA",
                "-keyout",
                "ca.key",
                "-out",
                "ca.pem",
            ],
            cwd=folder,
            check=True,
            capture_output=True,
        )
        (folder / "settings.json").write_text(
            json.dumps({"listeners": [{"transport": "tcp", "port": 1234}]})
        )
        identity = uuid.uuid4().hex
        for uid in (os.getuid() + 1, os.getuid()):
            client, server = socket.socketpair()
            with client, server:
                client.sendall(f"{identity}:tcp".encode())
                client.shutdown(socket.SHUT_WR)
                serve(server, uid, folder, "panel.example.com")
                server.shutdown(socket.SHUT_WR)
                result = client.recv(32768).decode()
                if uid != os.getuid():
                    self.assertFalse(result)
                    continue
                self.assertIn("remote panel.example.com 1234", result)
                tunneled = advertise_openvpn(result.encode(), "iran.example.com", 443).decode()
                self.assertEqual(
                    tunneled,
                    result.replace("remote panel.example.com 1234", "remote iran.example.com 443"),
                )
                result = tunneled
                self.assertIn("auth-user-pass\n", result)
                self.assertNotIn((folder / "ca.key").read_text(), result)
                (folder / "cert.pem").write_text(result.split("<cert>\n")[1].split("</cert>")[0])
                subprocess.run(
                    ["openssl", "verify", "-purpose", "sslclient", "-CAfile", "ca.pem", "cert.pem"],
                    cwd=folder,
                    check=True,
                    capture_output=True,
                )
                self.assertIn(
                    identity,
                    subprocess.check_output(
                        ["openssl", "x509", "-noout", "-subject", "-in", "cert.pem"],
                        cwd=folder,
                        text=True,
                    ),
                )
        with self.assertRaises(ValueError):
            issue(folder, identity, "udp", "panel.example.com")
        with self.assertRaises(ValueError):
            issue(folder, identity, "tcp", "host\nup injected")

    def test_network_scope(self):
        state = {
            "tunnels": {"fpudp": "10.10.0.0/24", "fptcp": "10.11.0.0/24"},
            "uplink": "eth0",
            "forwarding": 0,
        }
        config = rules(state)
        self.assertEqual(config.count("masquerade"), 2)
        self.assertIn("169.254.0.0/16", config)
        self.assertNotIn("flush ruleset", config)
        with self.assertRaises(ValueError):
            rules(dict(state, uplink='bad"'))
