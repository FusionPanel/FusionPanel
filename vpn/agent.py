"""Read-only socket-activated service. Runs separately from Django."""

import json
import pwd
import socket
import subprocess

from .status import REQUEST, State, peer_uid, receive

UNITS = {
    "openvpn_udp": "openvpn-server@fp-udp.service",
    "openvpn_tcp": "openvpn-server@fp-tcp.service",
    "amneziawg": "awg-quick@fpawg.service",
    "trusttunnel": "fusionpanel-trusttunnel.service",
}


def inspect_units():
    result = dict.fromkeys(UNITS, State.UNKNOWN)
    try:
        proc = subprocess.run(
            ["/usr/bin/systemctl", "show", "--property=Id,LoadState,ActiveState", *UNITS.values()],
            capture_output=True,
            text=True,
            timeout=1.2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return result
    names = {unit: name for name, unit in UNITS.items()}
    for block in proc.stdout.strip().split("\n\n"):
        fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        name = names.get(fields.get("Id"))
        if not name:
            continue
        if fields.get("LoadState") == "not-found":
            result[name] = State.INACTIVE
        elif fields.get("LoadState") == "loaded":
            result[name] = {
                "active": State.RUNNING,
                "inactive": State.INACTIVE,
                "activating": State.STARTING,
                "deactivating": State.STOPPING,
                "failed": State.FAILED,
            }.get(fields.get("ActiveState"), State.UNKNOWN)
    return result


def serve(conn, allowed_uid):
    if peer_uid(conn) != allowed_uid:
        return
    if receive(conn, len(REQUEST)) != REQUEST:
        return
    conn.sendall(json.dumps(inspect_units()).encode())


if __name__ == "__main__":
    with socket.socket(fileno=0) as connection:
        try:
            serve(connection, pwd.getpwnam("fusionpanel").pw_uid)
        except (ValueError, OSError):
            pass
