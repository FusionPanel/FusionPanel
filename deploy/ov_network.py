"""OpenVPN up/down hook. Scope IPv4 forwarding to the selected uplink and TUNs."""

import fcntl
import ipaddress
import json
import os
import re
import subprocess
from pathlib import Path

RUN = Path("/run/fusionpanel-ov-network")
TABLE = "fp_openvpn"
BLOCKED = "0.0.0.0/8, 10.0.0.0/8, 100.64.0.0/10, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, 192.168.0.0/16, 198.18.0.0/15, 224.0.0.0/3"


def run(*args, data=None):
    return subprocess.run(args, input=data, check=True, text=True, capture_output=True).stdout


def forwarding(dev):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,14}", dev):
        raise ValueError("Invalid interface")
    return Path("/proc/sys/net/ipv4/conf") / dev / "forwarding"


def rules(state):
    wan = state["uplink"]
    forwarding(wan)
    tunnels = state["tunnels"]
    if not tunnels or not tunnels.keys() <= {"fpudp", "fptcp", "fpawg"} or wan in tunnels:
        raise ValueError("Invalid interfaces")
    result = [
        f"table inet {TABLE} {{",
        "chain input { type filter hook input priority -5; policy accept;",
    ]
    for dev in tunnels:
        result.append(f'iifname "{dev}" drop')
    result += ["}", "chain forward { type filter hook forward priority -5; policy accept;"]
    nat = []
    for dev, subnet in tunnels.items():
        net = ipaddress.IPv4Network(subnet)
        result.extend(
            [
                f'iifname "{dev}" ip daddr {{ {BLOCKED} }} drop',
                f'iifname "{dev}" oifname "{wan}" ip saddr {net} ct state new,established,related accept',
                f'iifname "{dev}" drop',
                f'iifname "{wan}" oifname "{dev}" ip daddr {net} ct state established,related accept',
                f'oifname "{dev}" drop',
            ]
        )
        nat.append(f'iifname "{dev}" oifname "{wan}" ip saddr {net} masquerade')
    if not state["forwarding"]:
        result.append(f'iifname "{wan}" meta nfproto ipv4 drop')
    result += [
        "}",
        "chain nat { type nat hook postrouting priority srcnat; policy accept;",
        *nat,
        "}",
        "}",
    ]
    return "\n".join(result) + "\n"


def apply(state):
    tables = run("/usr/sbin/nft", "list", "tables").splitlines()
    exists = f"table inet {TABLE}" in tables
    if exists and not (RUN / "state").exists():
        raise ValueError("Unmanaged table")
    batch = f"delete table inet {TABLE}\n" if exists else ""
    if state["tunnels"]:
        batch += rules(state)
    if batch:
        run("/usr/sbin/nft", "-c", "-f", "-", data=batch)
        run("/usr/sbin/nft", "-f", "-", data=batch)


def save(state):
    tmp = RUN / "state.new"
    tmp.write_text(json.dumps(state))
    tmp.replace(RUN / "state")


def update(dev, network):
    if dev not in ("fpudp", "fptcp", "fpawg"):
        raise ValueError("Unexpected tunnel")
    path = RUN / "state"
    if path.exists():
        state = json.loads(path.read_text())
    elif network:
        wan = json.loads(run("/usr/sbin/ip", "-j", "-4", "route", "get", "1.1.1.1"))[0]["dev"]
        state = {"uplink": wan, "forwarding": int(forwarding(wan).read_text()), "tunnels": {}}
    else:
        return
    uplink = forwarding(state["uplink"])
    if not network:
        state["tunnels"].pop(dev, None)
        if not state["tunnels"] and not state["forwarding"] and uplink.exists():
            uplink.write_text("0\n")
        apply(state)
        if state["tunnels"]:
            save(state)
        else:
            path.unlink(missing_ok=True)
        return
    state["tunnels"][dev] = str(network)
    apply(state)
    save(state)
    try:
        forwarding(dev).write_text("1\n")
        if not state["forwarding"]:
            uplink.write_text("1\n")
    except OSError:
        update(dev, None)
        raise


if __name__ == "__main__":
    RUN.mkdir(mode=0o700, exist_ok=True)
    with (RUN / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        net = None
        if os.environ["script_type"] == "up":
            net = ipaddress.IPv4Network(
                (os.environ["ifconfig_local"], os.environ["ifconfig_netmask"]), strict=False
            )
        update(os.environ["dev"], net)
