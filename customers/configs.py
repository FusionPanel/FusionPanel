"""Customer exports. Only public listener settings cross from the service manager."""

import base64
import ipaddress
import json
import os
import re
import subprocess
import tempfile
import time
import tomllib
import uuid
from pathlib import Path

import segno
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from django.db import connection
from django.http import HttpResponse
from django.shortcuts import render
from django.utils.crypto import salted_hmac
from django.utils.translation import gettext as _

from vpn.addresses import endpoint
from vpn.status import State

from .models import AccessPoint, Peer
from .services import log

PUBLIC = Path("/run/fusionpanel-access/public.json")


def cipher():
    key = salted_hmac("fusionpanel.profiles.v1", "device-and-vpn", algorithm="sha256").digest()
    return Fernet(base64.urlsafe_b64encode(key))


def seal(owner, secret):
    return cipher().encrypt(f"{owner}:{secret}".encode()).decode()


def reveal(owner, token):
    identity, value = cipher().decrypt(token.encode()).decode().split(":", 1)
    if identity != str(owner):
        raise ValueError
    return value


def available(user, states):
    return [
        (name, label, points)
        for name, label in (("amneziawg", "AmneziaWG"), ("trusttunnel", "TrustTunnel"))
        if getattr(user, name)
        and states.get(name) == State.RUNNING
        and (name != "trusttunnel" or user.tunnel_password)
        and (points := list(AccessPoint.objects.filter(endpoint=name, enabled=True)))
    ]


def peer_for(device, net):
    # All allocations share a pool, including downloads for different customers.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(41158021)")
    peer = Peer.objects.filter(device=device).first()
    if peer and peer.slot < net.num_addresses - 1:
        return peer
    used = set(Peer.objects.values_list("slot", flat=True))
    slot = next((i for i in range(2, net.num_addresses - 1) if i not in used), None)
    if slot is None:
        raise ValueError
    if peer:
        peer.slot = slot
        peer.save(update_fields=["slot"])
        return peer
    key = X25519PrivateKey.generate()
    return Peer.objects.create(
        device=device,
        slot=slot,
        public_key=base64.b64encode(key.public_key().public_bytes_raw()).decode(),
        private_key=seal(device.pk, base64.b64encode(key.private_bytes_raw()).decode()),
    )


def direct_host():
    # Avoid a DNS lookup before the VPN is up. Behind NAT retain the configured address.
    address = os.environ.get("FUSION_SERVER_IPV4")
    if address and ipaddress.IPv4Address(address).is_global:
        return address
    return os.environ.get("FUSION_DOMAIN", "")


def amnezia(device, config, address):
    net = ipaddress.IPv4Network(config["subnet"])
    peer = peer_for(device, net)
    params = "".join(f"{k} = {v}\n" for k, v in config["obfuscation"].items())
    dns = ", ".join(config["servers"])
    return f"""[Interface]
PrivateKey = {reveal(device.pk, peer.private_key)}
Address = {net[peer.slot]}/32
DNS = {dns}
MTU = {config["mtu"]}
{params}
[Peer]
PublicKey = {config["public_key"]}
Endpoint = {address}
AllowedIPs = 0.0.0.0/0
PersistentKeepalive = 25
"""


def trust(user, config, address):
    # Use the installed endpoint's native export. Preserve TLS identity and trust anchor.
    text = config["template"]
    fields = {
        "addresses": [address],
        "dns_upstreams": ["tls://1.1.1.1"],
        "username": user.username,
        "password": reveal(user.pk, user.tunnel_password),
    }
    for key, value in fields.items():
        replacement = f"{key} = {json.dumps(value)}"
        text, count = re.subn(
            rf"^{key} = .*?$",
            lambda _, line=replacement: line,
            text,
            flags=re.MULTILINE,
        )
        if count != 1:
            raise ValueError
    parsed = tomllib.loads(text)
    if (
        parsed.get("skip_verification") is not False
        or parsed["hostname"] != config["domain"]
        or not fields.items() <= parsed.items()
    ):
        raise ValueError
    return text


CLIENT = "/usr/local/lib/fusionpanel/trusttunnel_client"


def deeplink(text):
    # Use the upstream converter offline. Neither passwords nor links enter argv.
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "endpoint.toml").write_text(text)
        for args in (
            [
                "--setup-wizard",
                "-m",
                "non-interactive",
                "-e",
                "endpoint.toml",
                "--settings",
                "client.toml",
            ],
            ["-c", "client.toml", "--export-deeplink"],
        ):
            result = subprocess.run(
                [CLIENT, *args], cwd=folder, timeout=5, check=True, capture_output=True, text=True
            )
        link = result.stdout.strip()
        if not re.fullmatch(r"tt://[?][!-~]+", link):
            raise ValueError
        return link


def download(request, user, device, protocol, point_id, states):
    unavailable = _("This connection is unavailable. Please choose another.")
    if (
        protocol not in ("amneziawg", "trusttunnel")
        or not getattr(user, protocol)
        or not device.enabled
        or user.state not in ("enabled", "waiting")
        or states.get(protocol) != State.RUNNING
        or (protocol == "trusttunnel" and not user.tunnel_password)
    ):
        return unavailable
    try:
        output = request.POST.get("format", "file")
        if output not in ("link", "qr", "file") or output == "link" and protocol != "trusttunnel":
            return unavailable
        point = AccessPoint.objects.select_for_update().get(
            pk=uuid.UUID(point_id or ""), endpoint=protocol, enabled=True
        )
        if time.time() - PUBLIC.stat().st_mtime > 30:
            return unavailable
        config = json.loads(PUBLIC.read_text())[protocol]
        host, port = (
            endpoint(direct_host(), config["port"])
            if point.automatic
            else endpoint(point.host, point.port)
        )
        address = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
        if protocol == "amneziawg":
            text = amnezia(device, config, address)
            filename = f"fp{device.pk.hex[:7]}{point.pk.hex[:5]}.conf"
        else:
            text = trust(user, config, address)
            filename = f"trusttunnel-{point.pk.hex[:8]}.toml"
        if output != "file" and protocol == "trusttunnel":
            text = deeplink(text)
        if output == "qr":
            response = HttpResponse(content_type="image/png")
            segno.make_qr(text, error="L").save(response, kind="png", scale=6)
        elif output == "link":
            response = render(
                request,
                "customers/import.html",
                {"link": text, "portal_page": True, "portal": user.portal},
            )
            response["Referrer-Policy"] = "no-referrer"
        else:
            response = HttpResponse(text, content_type="application/octet-stream")
            response["Content-Disposition"] = f'attachment; filename="{filename}"'
    except (
        AccessPoint.DoesNotExist,
        OSError,
        KeyError,
        ValueError,
        InvalidToken,
        subprocess.SubprocessError,
    ):
        return unavailable
    log(None, device, "export_" + protocol)
    response["X-Content-Type-Options"] = "nosniff"
    return response
