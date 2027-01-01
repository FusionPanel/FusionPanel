"""Reconcile dedicated listeners. Django runs with the panel account, never as root."""

import base64
import http.client
import ipaddress
import json
import pwd
import re
import secrets
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path("/etc/fusionpanel/services")
RUN = Path("/run/fusionpanel-access")
CLIENTS = RUN / "credentials.toml"
TT = "fusionpanel-trusttunnel.service"
AWG = "/usr/bin/awg"


def run(*args, data=None, **kwargs):
    return subprocess.run(
        args, input=data, text=True, capture_output=True, check=True, timeout=12, **kwargs
    ).stdout.strip()


def write(path, text, mode=0o600):
    tmp = path.with_suffix(".new")
    tmp.write_text(text)
    tmp.chmod(mode)
    tmp.replace(path)


def registry(clients):
    entries = []
    for name, password in sorted(clients.items()):
        if not re.fullmatch("[a-z0-9][a-z0-9_.-]{0,63}", name) or not re.fullmatch(
            "[ -~]{12,128}", password
        ):
            raise ValueError
        entries.append(f"[[client]]\nusername={json.dumps(name)}\npassword={json.dumps(password)}\n")
    return "".join(entries)


def deny():
    return "# empty\n" + registry({secrets.token_hex(32): secrets.token_hex(48)})


def credentials(clients):
    current = CLIENTS.read_text()
    wanted = registry(clients) if clients else (current if current.startswith("# empty\n") else deny())
    pending = RUN / "reload"
    if current != wanted:
        pending.touch()
        write(CLIENTS, wanted)
    if pending.exists():
        if (ROOT / "TrustTunnel" / "settings.json").exists():
            run("systemctl", "try-restart", TT)
        pending.unlink()


def key(value):
    raw = base64.b64decode(value, validate=True)
    if len(raw) != 32 or base64.b64encode(raw).decode() != value:
        raise ValueError
    return value


def apply_peers(net, actual, desired):
    wanted = {}
    for public, slot in desired.items():
        if type(slot) is not int or slot < 2:
            raise ValueError
        if slot < net.num_addresses - 1:
            wanted[key(public)] = f"{net[slot]}/32"
    for public in actual.keys() - wanted.keys():
        run(AWG, "set", "fpawg", "peer", key(public), "remove")
    for public, address in wanted.items():
        if actual.get(public) != address:
            run(AWG, "set", "fpawg", "peer", public, "allowed-ips", address)


def observe_awg(config, previous):
    net = ipaddress.IPv4Network(config["listeners"][0]["subnet"])
    actual = {}
    samples = {}
    for row in run(AWG, "show", "fpawg", "allowed-ips").splitlines():
        public, addresses = row.split(maxsplit=1)
        actual[key(public)] = addresses
    handshakes = dict(
        line.split() for line in run(AWG, "show", "fpawg", "latest-handshakes").splitlines()
    )
    for row in run(AWG, "show", "fpawg", "transfer").splitlines():
        public, up, down = row.split()
        up, down = int(up), int(down)
        old = previous.get(public)
        generation = old[0] if old and up >= old[1] and down >= old[2] else uuid.uuid4().hex
        samples[public] = [generation, up, down, int(handshakes.get(public, 0)) > 0]
    public = {k: config[k] for k in ("servers", "mtu", "obfuscation")}
    public.update(subnet=str(net), public_key=key(run(AWG, "show", "fpawg", "public-key")))
    return public, samples, net, actual


def observe_tt(config):
    generation = run("systemctl", "show", TT, "-p", "InvocationID", "--value")
    conn = http.client.HTTPConnection("127.0.0.1", config["metrics_port"], timeout=2)
    try:
        conn.request("GET", "/clients")
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError
        rows = json.loads(response.read(8388608))
    finally:
        conn.close()
    # v1.3.1 inbound grows on downloads, outbound on uploads.
    return {r["username"]: [generation, r["outbound"], r["inbound"], bool(r["sessions"])] for r in rows}


def snapshot(samples):
    user = pwd.getpwnam("fusionpanel")
    return json.loads(
        run(
            ".venv/bin/python",
            "manage.py",
            "access_snapshot",
            data=json.dumps(samples),
            user=user.pw_uid,
            group=user.pw_gid,
            extra_groups=[],
        )
    )


def settings(name):
    path = ROOT / name / "settings.json"
    if path.is_file():
        cfg = json.loads(path.read_text())
        if cfg.get("access_version") == 1:
            return cfg
    return None


def sync():
    awg = settings("AmneziaWG")
    tt = settings("TrustTunnel")
    public = {}
    samples = {}
    state = RUN / "samples.json"
    if awg and Path("/sys/class/net/fpawg").exists():
        previous = json.loads(state.read_text()) if state.exists() else {}
        info, samples["amneziawg"], net, actual = observe_awg(awg, previous)
        info["port"] = awg["listeners"][0]["port"]
        public["amneziawg"] = info
        write(state, json.dumps(samples["amneziawg"]))
    elif state.exists():
        state.unlink()
    if (
        tt
        and subprocess.run(["systemctl", "is-active", "--quiet", TT], timeout=3, check=False).returncode
        == 0
    ):
        try:
            samples["trusttunnel"] = observe_tt(tt)
        except (OSError, ValueError, http.client.HTTPException):
            # Withhold TrustTunnel access until reliable accounting resumes.
            print("TrustTunnel metrics unavailable", file=sys.stderr)
    if "trusttunnel" in samples:
        public["trusttunnel"] = {
            "template": (ROOT / "TrustTunnel" / "client.toml").read_text(),
            "domain": tt["domain"],
            "port": tt["listeners"][0]["port"],
        }
    desired = snapshot(samples) if samples else {"clients": {}}
    if "amneziawg" in samples:
        apply_peers(net, actual, desired["peers"])
    credentials(desired["clients"])
    write(RUN / "public.json", json.dumps(public), 0o644)


if __name__ == "__main__":
    if sys.argv[1:] == ["init"]:
        if not CLIENTS.exists():
            write(CLIENTS, deny())
            (RUN / "reload").touch()
        sys.exit()
    while True:
        try:
            sync()
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
            print(
                "Access sync failed. Withdrawing managed access.",
                type(exc).__name__,
                file=sys.stderr,
                flush=True,
            )
            (RUN / "public.json").unlink(missing_ok=True)
            credentials({})
            if settings("AmneziaWG") and Path("/sys/class/net/fpawg").exists():
                for public in run(AWG, "show", "fpawg", "peers").splitlines():
                    run(AWG, "set", "fpawg", "peer", key(public), "remove")
        time.sleep(5)
