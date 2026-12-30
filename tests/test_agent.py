import json
import os
import socket
import subprocess
import unittest
from unittest.mock import patch

from vpn import agent, status


class StatusTests(unittest.TestCase):
    def test_socket(self):
        client, server = socket.socketpair()
        with (
            client,
            server,
            patch.object(agent, "inspect_units", return_value={"openvpn_udp": "active"}),
        ):
            client.sendall(status.REQUEST)
            client.shutdown(socket.SHUT_WR)
            agent.serve(server, os.getuid())
            self.assertEqual(json.loads(client.recv(512)), {"openvpn_udp": "active"})

    def test_rejection(self):
        for request, uid in [
            (status.REQUEST, os.getuid() + 1),
            (b'{"operation":"stop"}', os.getuid()),
            (status.REQUEST + b"!", os.getuid()),
        ]:
            client, server = socket.socketpair()
            with client, server, patch.object(agent, "inspect_units") as inspect:
                client.sendall(request)
                client.shutdown(socket.SHUT_WR)
                try:
                    agent.serve(server, uid)
                except ValueError:
                    self.assertGreater(len(request), len(status.REQUEST))
                inspect.assert_not_called()

    def test_service_states(self):
        with patch.object(subprocess, "run") as run:
            run.return_value.stdout = """Id=openvpn-server@fp-udp.service
ActiveState=active
LoadState=loaded

Id=openvpn-server@fp-tcp.service
ActiveState=failed
LoadState=loaded

Id=awg-quick@fpawg.service
LoadState=not-found
"""
            self.assertEqual(
                agent.inspect_units(),
                {
                    "openvpn_udp": "running",
                    "openvpn_tcp": "failed",
                    "amneziawg": "inactive",
                    "trusttunnel": "unknown",
                },
            )
            run.side_effect = subprocess.TimeoutExpired("systemctl", 1)
            self.assertEqual(set(agent.inspect_units().values()), {"unknown"})

    def test_validate_response(self):
        with (
            patch.object(socket, "socket"),
            patch.object(status, "peer_uid", return_value=0),
            patch.object(status, "receive") as receive,
        ):
            for payload in (
                b"[]",
                b"{}",
                b"invalid",
                json.dumps(dict.fromkeys(status.SERVICES, "bogus")),
            ):
                receive.return_value = payload
                self.assertIsNone(status.snapshot())
            receive.return_value = json.dumps(dict.fromkeys(status.SERVICES, "running"))
            self.assertEqual(status.snapshot()["amneziawg"], status.State.RUNNING)
