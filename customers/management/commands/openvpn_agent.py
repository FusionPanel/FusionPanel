"""Each root-only socket accepts one OpenVPN process on a fixed transport."""

import os
import socket

from django.core.management.base import BaseCommand
from django.db import connections

from customers.openvpn import Monitor
from vpn.status import peer_uid


class Command(BaseCommand):
    requires_system_checks = ()

    def add_arguments(self, parser):
        parser.add_argument("listener", choices=["udp", "tcp"])

    def handle(self, *args, **opts):
        if os.getenv("LISTEN_FDS") != "1" or os.getenv("LISTEN_PID") != str(os.getpid()):
            raise RuntimeError("Requires systemd socket activation")
        with socket.socket(fileno=3) as listener:
            conn, _ = listener.accept()
            with conn:
                if peer_uid(conn) == 0:
                    try:
                        Monitor(opts["listener"], conn).run()
                    except Exception:  # noqa: BLE001 - close the socket without printing credentials
                        # Management input can contain secrets. Never log raw events.
                        self.stderr.write("OpenVPN monitor stopped. Check the database and listener.")
                    finally:
                        connections.close_all()
