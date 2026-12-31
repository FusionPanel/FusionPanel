"""Socket-activated OpenVPN profile issuer. No database or network access."""

import ipaddress
import json
import os
import pwd
import re
import socket
import subprocess
import tempfile
from pathlib import Path

from .status import peer_uid, receive


def issue(directory, identity, transport, host):
    if not re.fullmatch("[a-f0-9]{32}", identity) or transport not in ("udp", "tcp"):
        raise ValueError
    if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", host):
        raise ValueError
    if re.fullmatch("[0-9.]+", host):
        ipaddress.IPv4Address(host)
    settings = json.loads((directory / "settings.json").read_text())
    port = next((int(i["port"]) for i in settings["listeners"] if i["transport"] == transport), 0)
    if not 1 <= port <= 65535:
        raise ValueError
    with tempfile.TemporaryDirectory() as tmp:

        def openssl(*args):
            return subprocess.run(
                ["/usr/bin/openssl", *args], capture_output=True, check=True, cwd=tmp, timeout=4
            ).stdout.decode()

        openssl(
            "req",
            "-new",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-nodes",
            "-subj",
            "/CN=" + identity,
            "-keyout",
            "key",
            "-out",
            "csr",
        )
        Path(tmp, "ext").write_text(
            "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=clientAuth\n"
        )
        cert = openssl(
            "x509",
            "-req",
            "-in",
            "csr",
            "-CA",
            directory / "ca.pem",
            "-CAkey",
            directory / "ca.key",
            "-set_serial",
            "0x" + identity,
            "-days",
            "365",
            "-extfile",
            "ext",
        )
        key = Path(tmp, "key").read_text()
    ca = (directory / "ca.pem").read_text()
    proto = "tcp-client" if transport == "tcp" else "udp"
    return f"""client
dev tun
proto {proto}
remote {host} {port}
nobind
persist-tun
remote-cert-tls server
verify-x509-name "FusionPanel Server" name
tls-version-min 1.2
auth-user-pass
<ca>
{ca}</ca>
<cert>
{cert}</cert>
<key>
{key}</key>
""".encode()


def serve(conn, allowed_uid, folder, host):
    if peer_uid(conn) != allowed_uid:
        return
    identity, transport = receive(conn, 48).decode("ascii").split(":")
    conn.sendall(issue(folder, identity, transport, host))


if __name__ == "__main__":
    os.umask(0o077)
    with socket.socket(fileno=0) as conn:
        try:
            serve(
                conn,
                pwd.getpwnam("fusionpanel").pw_uid,
                Path(os.environ["CREDENTIALS_DIRECTORY"]),
                os.environ["FUSION_DOMAIN"],
            )
        except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError):
            raise SystemExit(1) from None
