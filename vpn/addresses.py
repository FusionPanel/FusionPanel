"""Validation shared by the panel and profile renderer. Never resolve a relay here."""

import ipaddress
import re


def hostname(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 253 or not value.isascii() or "%" in value:
        raise ValueError
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        pass
    labels = value.split(".")
    if len(labels) < 2 or not labels[-1][0:1].isalpha():
        raise ValueError
    if not all(
        re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", label) for label in labels
    ):
        raise ValueError
    return value.lower()


def endpoint(host, port):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError
    return hostname(host), port


def advertise_openvpn(payload, host, port):
    host, port = endpoint(host, port)
    lines = payload.splitlines(keepends=True)
    remotes = [i for i, line in enumerate(lines) if line.split()[:1] == [b"remote"]]
    if len(remotes) != 1:
        raise ValueError
    lines[remotes[0]] = f"remote {host} {port}\n".encode("ascii")
    return b"".join(lines)
