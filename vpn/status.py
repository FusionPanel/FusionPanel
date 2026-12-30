"""One bounded request per local connection. No arbitrary unit names on the wire."""

import json
import socket
import struct
import time
from enum import StrEnum

SOCKET = "/run/fusionpanel-agent.sock"
REQUEST = b'{"v":1,"operation":"status"}'
SERVICES = {
    "openvpn_udp": "OpenVPN · UDP",
    "openvpn_tcp": "OpenVPN · TCP",
    "amneziawg": "AmneziaWG",
    "trusttunnel": "TrustTunnel",
}


class State(StrEnum):
    RUNNING = "running"
    INACTIVE = "inactive"
    FAILED = "failed"
    STARTING = "starting"
    STOPPING = "stopping"
    UNKNOWN = "unknown"


def peer_uid(conn):
    return struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]


def receive(conn, limit):
    deadline = time.monotonic() + 2
    data = bytearray()
    while len(data) <= limit:
        conn.settimeout(max(0, deadline - time.monotonic()))
        chunk = conn.recv(limit + 1 - len(data))
        if not chunk:
            return bytes(data)
        data.extend(chunk)
    raise ValueError("Message too large")


def snapshot():
    try:
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(2)
            conn.connect(SOCKET)
            # The listener belongs to systemd, even with a dynamic service user.
            if peer_uid(conn) != 0:
                raise ValueError("Unexpected listener")
            conn.sendall(REQUEST)
            conn.shutdown(socket.SHUT_WR)
            result = json.loads(receive(conn, 512))
        if not isinstance(result, dict) or result.keys() != SERVICES.keys():
            raise ValueError("Unexpected service list")
        return {name: State(result[name]) for name in SERVICES}
    except (OSError, ValueError, TypeError):
        return None
