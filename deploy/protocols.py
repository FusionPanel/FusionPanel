"""Local operator menu. Only fixed adapters and validated typed inputs reach root tools."""

import copy
import fcntl
import hashlib
import ipaddress
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deploy import ownership
from fusionpanel.dns_profiles import PROFILES

ROOT = Path("/etc/fusionpanel/services")
UNITS = Path("/etc/systemd/system")
SERVICES = ("AmneziaWG", "OpenVPN", "TrustTunnel")
PRIVATE = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
COLOR = sys.stdout.isatty() and os.getenv("TERM") != "dumb" and not os.getenv("NO_COLOR")
LOG = None


class Back(Exception):
    pass


def paint(text, color=96):
    return f"\033[1;{color}m{text}\033[0m" if COLOR else text


def ask(label, default="", valid=bool, hint="Choose one of the listed options."):
    while True:
        value = (
            input(f"\n     {label}{f' [{default}]' if default else ''} {paint('›', 93)} ").strip()
            or default
        )
        if value == "0":
            raise Back
        if valid(value):
            return value
        print(paint("  !  " + hint, 91))


def choose(label, choices, default=""):
    print()
    for idx, name in enumerate(choices, 1):
        print(f"     {paint(f'[{idx}]', 93)}  {name}")
    return int(ask(label, default, lambda x: x in map(str, range(1, len(choices) + 1))))


def number(label, default, low, high):
    return int(
        ask(
            label,
            str(default),
            lambda x: x.isascii() and x.isdigit() and len(x) <= 10 and low <= int(x) <= high,
            f"Enter a number from {low} to {high}.",
        )
    )


def dns():
    previous = None
    for index, profile in enumerate(PROFILES, 1):
        if previous != profile.provider:
            print(paint("\n  ◆  " + profile.provider, 95))
            previous = profile.provider
        print(
            f"     {index:2}. {profile.name} — {profile.purpose}\n         {paint('    '.join(profile.ipv4))}"
        )
    print("\n     14. Custom DNS\n      0. Back")
    print("\n     ECS shares a network prefix with authoritative DNS servers.")
    selected = number("DNS profile", 1, 1, 14)
    if selected < 14:
        profile = PROFILES[selected - 1]
        return {
            "profile": f"{profile.provider} {profile.name}",
            "purpose": profile.purpose,
            "servers": list(profile.ipv4),
        }

    def address(value):
        try:
            ip = ipaddress.IPv4Address(value)
            return not (ip.is_unspecified or ip.is_multicast or ip.is_loopback)
        except ValueError:
            return False

    primary = ask("Primary DNS", valid=address, hint="Enter a valid IPv4 address.")
    secondary = ask(
        "Secondary DNS (optional)",
        valid=lambda x: not x or (x != primary and address(x)),
        hint="Use a different IPv4 address or leave blank.",
    )
    return {
        "profile": "Custom",
        "purpose": "Operator supplied",
        "servers": [primary] + ([secondary] if secondary else []),
    }


def output(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL).strip()


def configurations():
    for name in SERVICES:
        file = ROOT / name / "settings.json"
        if file.is_file():
            config = json.loads(file.read_text())
            if config.get("name") != name or any(
                item["transport"] not in ("udp", "tcp") for item in config["listeners"]
            ):
                raise ValueError(f"Invalid settings for {name}.")
            yield config


def networks():
    result = []
    for route in json.loads(output("ip", "-j", "-4", "route", "show", "table", "all")):
        if route.get("dst", "default") != "default":
            result.append(ipaddress.ip_network(route["dst"], strict=False))
    for config in configurations():
        result.extend(ipaddress.ip_network(x["subnet"]) for x in config["listeners"] if "subnet" in x)
    return result


def subnet(label, start, used):
    def available(value):
        try:
            net = ipaddress.IPv4Network(value)
            return (
                net.prefixlen <= 29
                and any(net.subnet_of(block) for block in PRIVATE)
                and not any(net.overlaps(existing) for existing in used)
            )
        except ValueError:
            return False

    default = next(
        (f"10.{i}.0.0/24" for i in [*range(start, 256), *range(start)] if available(f"10.{i}.0.0/24")),
        "",
    )
    value = ask(
        label, default, available, "Enter an unused private IPv4 network in CIDR form, /29 or larger."
    )
    used.append(ipaddress.ip_network(value))
    return str(used[-1])


def available_port(port, transports):
    for config in configurations():
        for item in config["listeners"]:
            if item["transport"] in transports and item["port"] == port:
                return False
    return all(not output("ss", "-H", "-ln" + kind[0], f"sport = :{port}") for kind in transports)


def port(label, default, transports):
    while True:
        value = number(label, default, 1, 65535)
        if available_port(value, transports):
            return value
        print(paint("  !  Port already in use.", 91))


def wizard(name):
    print(paint(f"\n  ◆  Install {name}"))
    print("     Enter 0 to cancel.")
    config = {"name": name, "listeners": []}
    if name == "TrustTunnel":
        domain = ask(
            "Domain (optional)",
            valid=lambda s: (
                not s
                or (
                    len(s) <= 253
                    and re.fullmatch(r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", s.lower())
                )
            ),
            hint="Enter a DNS name or leave blank.",
        ).lower()
        value = port("TCP and UDP port", 4443, ("tcp", "udp"))
        config["listeners"] = [{"transport": kind, "port": value} for kind in ("tcp", "udp")]
        config["domain"] = domain or "vpn.invalid"
        choices = ["Let's Encrypt", "Self-signed", "Existing certificate"] if domain else ["Self-signed"]
        config["certificate"] = choices[choose("Certificate", choices, "1") - 1]
        if config["certificate"] == "Existing certificate":
            for field in ("certificate chain", "private key"):
                config[field] = ask(
                    "Absolute path to " + field,
                    valid=lambda p: p.startswith("/") and Path(p).is_file(),
                    hint="Enter an existing absolute file path.",
                )
        return config
    used = networks()
    if name == "OpenVPN":
        mode = choose("Transport", ["UDP", "TCP", "Both UDP and TCP"], "3")
        for idx, kind in enumerate(("udp", "tcp"), 1):
            if mode in (idx, 3):
                config["listeners"].append(
                    {
                        "transport": kind,
                        "port": port(kind.upper() + " port", 1194, (kind,)),
                        "subnet": subnet(kind.upper() + " subnet", 7 + idx, used),
                    }
                )
    else:
        config["listeners"].append(
            {
                "transport": "udp",
                "port": port("UDP port", 51820, ("udp",)),
                "subnet": subnet("VPN subnet", 7, used),
            }
        )
        config["mtu"] = number("MTU", 1420, 1280, 1500)
        custom = choose("Obfuscation", ["Automatic", "Custom"], "1") == 2
        params = {"Jc": 4, "Jmin": 40, "Jmax": 70, "S1": 30, "S2": 60}
        params.update({f"H{i + 1}": secrets.randbelow(250000000) + 300000000 * i + 10 for i in range(4)})
        if custom:
            for key, default in params.items():
                limit = 2147483647 if key.startswith("H") else 128 if key == "Jc" else 1200
                params[key] = number(key, min(default, limit), 1, limit)
            if (
                params["Jmin"] > params["Jmax"]
                or params["S1"] + 56 == params["S2"]
                or len(set(list(params.values())[-4:])) != 4
            ):
                raise ValueError("Check packet sizes and ensure four distinct headers.")
        config["obfuscation"] = params
    config.update(dns())
    return config


def review(config):
    print(paint("\n  ◆  " + config["name"] + " settings"))
    for item in config["listeners"]:
        print(f"     {item['transport'].upper()} port {item['port']}    {item.get('subnet', '')}")
    for key in ("domain", "certificate", "mtu", "obfuscation", "profile", "purpose", "servers"):
        if key in config:
            value = config[key]
            if isinstance(value, list):
                value = "   ".join(value)
            if isinstance(value, dict):
                value = " ".join(f"{k}={v}" for k, v in value.items())
            print(f"     {key.title():14} {value}")


def run(*args, **kwargs):
    subprocess.run(args, check=True, stdout=LOG, stderr=LOG, stdin=subprocess.DEVNULL, **kwargs)


def download(url, target, digest):
    run(
        "curl",
        "-fsSL",
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "--retry",
        "2",
        "-o",
        target,
        url,
    )
    with target.open("rb") as data:
        if hashlib.file_digest(data, "sha256").hexdigest() != digest:
            raise ValueError("The download checksum did not match. Installation stopped.")


def apt(*packages):
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    run("apt-get", "update", env=env)
    run(sys.executable, "-I", Path(__file__).with_name("ownership.py"), "install", *packages, env=env)


def units(config):
    if config["name"] == "OpenVPN":
        return ["openvpn-server@fp-" + i["transport"] for i in config["listeners"]]
    if config["name"] == "AmneziaWG":
        return ["awg-quick@fpawg"]
    return ["fusionpanel-trusttunnel"]


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".new")
    tmp.write_text(data)
    tmp.replace(path)


def openssl(*args):
    run("openssl", *args)


def openvpn_config(item, folder, servers):
    net = ipaddress.IPv4Network(item["subnet"])
    kind = item["transport"]
    lines = [
        f"port {item['port']}",
        "proto " + ("udp4" if kind == "udp" else "tcp4-server"),
        f"dev fp{kind}",
        "dev-type tun",
        "topology subnet",
        f"server {net.network_address} {net.netmask}",
        f"ca {folder}/ca.pem",
        f"cert {folder}/server.pem",
        f"key {folder}/server.key",
        "dh none",
        "tls-version-min 1.2",
        "verify-client-cert require",
        "remote-cert-tls client",
        "disable-dco",
        "script-security 2",
        'up "/usr/bin/python3 -I /opt/fusionpanel/current/deploy/ov_network.py"',
        'down "/usr/bin/python3 -I /opt/fusionpanel/current/deploy/ov_network.py"',
        'push "redirect-gateway def1"',
        f"management /run/fusionpanel-openvpn-{kind}.sock unix",
        "management-client",
        "management-client-auth",
        "keepalive 10 120",
        "persist-tun",
    ]
    lines.extend(f'push "dhcp-option DNS {ip}"' for ip in servers)
    return "\n".join(lines) + "\n"


def openvpn(config, folder, refresh=True):
    if refresh:
        apt("openvpn")
    if not (folder / "server.pem").exists():
        openssl(
            "req",
            "-x509",
            "-newkey",
            "rsa:3072",
            "-nodes",
            "-days",
            "3650",
            "-subj",
            "/CN=FusionPanel CA",
            "-addext",
            "basicConstraints=critical,CA:TRUE",
            "-keyout",
            folder / "ca.key",
            "-out",
            folder / "ca.pem",
        )
        openssl(
            "req",
            "-newkey",
            "rsa:3072",
            "-nodes",
            "-subj",
            "/CN=FusionPanel Server",
            "-keyout",
            folder / "server.key",
            "-out",
            folder / "server.csr",
        )
        write(
            folder / "server.ext",
            "basicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n",
        )
        openssl(
            "x509",
            "-req",
            "-in",
            folder / "server.csr",
            "-CA",
            folder / "ca.pem",
            "-CAkey",
            folder / "ca.key",
            "-CAcreateserial",
            "-days",
            "365",
            "-extfile",
            folder / "server.ext",
            "-out",
            folder / "server.pem",
        )
    for item in config["listeners"]:
        path = Path("/etc/openvpn/server") / ("fp-" + item["transport"] + ".conf")
        write(path, openvpn_config(item, folder, config["servers"]))


def install_awg_tools():
    if platform.machine() != "x86_64":
        raise ValueError("AmneziaWG packages currently require x86_64.")
    base = "https://ppa.launchpadcontent.net/amnezia/ppa/ubuntu/pool/main/a/"
    packages = [
        (
            "amneziawg-linux-kmod/amneziawg-dkms_1.0.0-0~202611131435+63ed35d~ubuntu26.04.1_all.deb",
            "a7bc2ed12fc42306fc39724bb731805db040fb8fc1ca42996cf37cc8d99fe9fb",
        ),
        (
            "amneziawg/amneziawg-tools_1.0.20210914-0~202609140833+ee0f0a9~ubuntu26.04.1_amd64.deb",
            "b4832405e4e82c02ce5cc70151ee02c23f1a9cfe3ab078b8c5f3579a9213e4e0",
        ),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for suffix, digest in packages:
            path = Path(tmp) / Path(suffix).name
            download(base + suffix, path, digest)
            paths.append(path)
        apt("nftables", "linux-headers-" + platform.release(), *paths)
    run("modprobe", "amneziawg")


def amnezia(config, folder, refresh=True):
    if refresh:
        install_awg_tools()
    key = folder / "private.key"
    if not key.exists():
        write(key, output("awg", "genkey"))
    item = config["listeners"][0]
    net = ipaddress.IPv4Network(item["subnet"])
    text = (
        f"[Interface]\nAddress = {net[1]}/{net.prefixlen}\nListenPort = {item['port']}\n"
        f"MTU = {config['mtu']}\nPrivateKey = {key.read_text().strip()}\n"
    )
    text += "".join(f"{k} = {v}\n" for k, v in config["obfuscation"].items())
    config["access_version"] = 1
    hook = "/usr/bin/python3 -I /opt/fusionpanel/current/deploy/ov_network.py"
    text += f"PostUp = env dev=fpawg script_type=up ifconfig_local={net[1]} ifconfig_netmask={net.netmask} {hook}\n"
    text += f"PostDown = env dev=fpawg script_type=down {hook}\n"
    write(Path("/etc/amnezia/amneziawg/fpawg.conf"), text)


def trust_config(port, directory, metrics=1987):
    return f'''listen_address = "0.0.0.0:{port}"
ipv6_available = false
allow_private_network_connections = false
credentials_file = "{directory}/credentials.toml"
[metrics]
address = "127.0.0.1:{metrics}"
per_client_metrics = true
[listen_protocols.http1]
[listen_protocols.http2]
[listen_protocols.quic]
[forward_protocol]
direct = {{}}
'''


def trust_template(binary, domain, chain, key, port):
    # Bootstrap a native client template with disposable credentials. Never publish a server key.
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        write(folder / "credentials.toml", '[[client]]\nusername="sample"\npassword="example"\n')
        write(folder / "vpn.toml", trust_config(port, tmp))
        write(
            folder / "hosts.toml",
            f'[[main_hosts]]\nhostname="{domain}"\ncert_chain_path="{chain}"\nprivate_key_path="{key}"\n',
        )
        raw = output(
            binary,
            folder / "vpn.toml",
            folder / "hosts.toml",
            "-c",
            "sample",
            "-a",
            f"127.0.0.1:{port}",
            "-f",
            "toml",
        )
        text = raw[raw.index("hostname = ") :].replace("has_ipv6 = true", "has_ipv6 = false")
        parsed = tomllib.loads(text)
        if parsed["hostname"] != domain or parsed["skip_verification"] or "PRIVATE KEY" in text:
            raise ValueError("Unsafe TrustTunnel client template")
        return text


def install_endpoint(binary, release, digest):
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "endpoint.tar.gz"
        download(
            "https://github.com/TrustTunnel/TrustTunnel/releases/download/v1.3.1/" + release + ".tar.gz",
            archive,
            digest,
        )
        run("tar", "-xzf", archive, "-C", tmp, "--no-same-owner", release + "/trusttunnel_endpoint")
        run("install", "-D", "-m", "0755", Path(tmp) / release / "trusttunnel_endpoint", binary)


def install_client_exporter(arch, binary):
    digests = {
        "x86_64": "99e764bb2c080f7a60c441b51ad75fa7ec00e6c8a80afe36030af37201ba32f7",
        "aarch64": "837ec64520d546cdf8e7a327614589f64dc6c4f30e408e3788de7bfaef05b52b",
    }
    release = "trusttunnel_client-v1.3.0-linux-" + arch
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "client.tar.gz"
        download(
            "https://github.com/TrustTunnel/TrustTunnelClient/releases/download/v1.3.0/"
            + release
            + ".tar.gz",
            archive,
            digests[arch],
        )
        member = release + "/trusttunnel_client"
        run("tar", "-xzf", archive, "-C", tmp, "--no-same-owner", member)
        run("install", "-D", "-m", "0755", Path(tmp) / member, binary)


def trusttunnel(config, folder, refresh=True):
    arch = platform.machine()
    digests = {
        "x86_64": "29fd330eafab37eb8ab668dcbd57aa8f99b46e26b268e5dc9b416a483fadca97",
        "aarch64": "b82795893d50ea1ffe92fe5712d14282a024e87ee968cca25afdc4cb0aae6238",
    }
    if arch not in digests:
        raise ValueError("No matching TrustTunnel release for this CPU.")
    release = "trusttunnel-v1.3.1-linux-" + arch
    binary = Path("/usr/local/lib/fusionpanel/trusttunnel_endpoint")
    # The installer uses umask 077. The endpoint and web exporter run as separate users.
    run("install", "-d", "-m", "0755", binary.parent)
    if refresh:
        install_endpoint(binary, release, digests[arch])
    exporter = binary.with_name("trusttunnel_client")
    if refresh or not exporter.exists():
        install_client_exporter(arch, exporter)
    domain = config["domain"]
    chain, key = folder / "cert.pem", folder / "key.pem"
    if config["certificate"] == "Self-signed":
        if not chain.exists():
            openssl(
                "req",
                "-newkey",
                "rsa:3072",
                "-x509",
                "-nodes",
                "-days",
                "365",
                "-subj",
                f"/CN={domain}",
                "-addext",
                f"subjectAltName=DNS:{domain}",
                "-keyout",
                key,
                "-out",
                chain,
            )
    elif config["certificate"] == "Existing certificate":
        chain, key = Path(config["certificate chain"]).resolve(), Path(config["private key"]).resolve()
        if any(not re.fullmatch(r"/[A-Za-z0-9_./+-]+", str(p)) for p in (chain, key)):
            raise ValueError("Use simple absolute certificate paths without spaces.")
    else:
        if not (ownership.RENEWALS / "fp-trusttunnel.conf").exists():
            ownership.record("certificates", "fp-trusttunnel")
        run(
            "certbot",
            "certonly",
            "--webroot",
            "-w",
            "/var/lib/fusionpanel/acme",
            "--non-interactive",
            "--agree-tos",
            "--register-unsafely-without-email",
            "--keep-until-expiring",
            "--cert-name",
            "fp-trusttunnel",
            "-d",
            domain,
        )
        certs = Path("/etc/letsencrypt/live/fp-trusttunnel")
        chain, key = certs / "fullchain.pem", certs / "privkey.pem"
        hook = Path("/etc/letsencrypt/renewal-hooks/deploy/fp-trusttunnel")
        write(
            hook,
            '#!/bin/sh\nif [ "$RENEWED_LINEAGE" = /etc/letsencrypt/live/fp-trusttunnel ]; then systemctl try-restart fusionpanel-trusttunnel; fi\n',
        )
        hook.chmod(0o700)
        run("systemctl", "enable", "--now", "certbot.timer")
    if "does match certificate" not in output(
        "openssl", "x509", "-in", chain, "-noout", "-checkhost", domain
    ):
        raise ValueError("The certificate must match the TLS hostname.")
    data = "/run/credentials/fusionpanel-trusttunnel.service"
    port = config["listeners"][0]["port"]
    metrics = config.get("metrics_port", 1987)
    while metrics == port or not available_port(metrics, ("tcp",)):
        metrics = 20000 + secrets.randbelow(30000)
    config.update(access_version=1, metrics_port=metrics)
    write(folder / "client.toml", trust_template(binary, domain, chain, key, port))
    write(folder / "vpn.toml", trust_config(port, data, metrics))
    write(
        folder / "hosts.toml",
        f'[[main_hosts]]\nhostname = "{domain}"\ncert_chain_path = "{data}/cert.pem"\nprivate_key_path = "{data}/key.pem"\n',
    )
    unit = f"""[Unit]
Description=FusionPanel TrustTunnel
Wants=fusionpanel-access.service
After=network-online.target fusionpanel-access.service
[Service]
DynamicUser=yes
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
AmbientCapabilities=CAP_NET_BIND_SERVICE
LoadCredential=cert.pem:{chain}
LoadCredential=key.pem:{key}
LoadCredential=vpn.toml:{folder}/vpn.toml
LoadCredential=hosts.toml:{folder}/hosts.toml
LoadCredential=credentials.toml:/run/fusionpanel-access/credentials.toml
UMask=0077
RuntimeDirectory=fp-trusttunnel
RuntimeDirectoryMode=0700
ExecStart={binary} {data}/vpn.toml {data}/hosts.toml
Restart=on-failure
[Install]
WantedBy=multi-user.target
"""
    write(UNITS / "fusionpanel-trusttunnel.service", unit)
    run("systemctl", "daemon-reload")


def active(config):
    return all(
        subprocess.run(["systemctl", "is-active", "--quiet", unit], check=False).returncode == 0
        for unit in units(config)
    )


def listening(config):
    return all(
        output("ss", "-H", "-ln" + item["transport"][0], f"sport = :{item['port']}")
        for item in config["listeners"]
    )


def files(config):
    if config["name"] == "OpenVPN":
        return [
            Path("/etc/openvpn/server") / ("fp-" + item["transport"] + ".conf")
            for item in config["listeners"]
        ]
    if config["name"] == "AmneziaWG":
        return [Path("/etc/amnezia/amneziawg/fpawg.conf")]
    return [
        UNITS / "fusionpanel-trusttunnel.service",
        Path("/etc/letsencrypt/renewal-hooks/deploy/fp-trusttunnel"),
    ]


def start(config):
    run("systemctl", "enable", "--now", *units(config))
    for _ in range(15):
        time.sleep(1)
        if active(config) and listening(config):
            return
    raise ValueError("Service or listener verification failed.")


ADAPTERS = {"OpenVPN": openvpn, "TrustTunnel": trusttunnel, "AmneziaWG": amnezia}


def install(config):
    name = config["name"]
    folder = ROOT / name
    if folder.exists() or any(path.exists() for path in files(config)):
        raise ValueError("Existing service files detected. No configuration overwritten.")
    for item in config["listeners"]:
        if not available_port(item["port"], [item["transport"]]):
            raise ValueError("A requested port is no longer free.")
        if "subnet" in item and any(
            ipaddress.ip_network(item["subnet"]).overlaps(n) for n in networks()
        ):
            raise ValueError("A selected network now overlaps an existing route.")
    if name != "TrustTunnel" and not Path("/dev/net/tun").exists():
        raise ValueError("This host has no TUN device.")
    folder.mkdir(mode=0o700, parents=True)
    started = False
    try:
        print("     Installing software and preparing protected configuration…", flush=True)
        ADAPTERS[name](config, folder)
        print("     Starting the service and checking listeners…", flush=True)
        started = True
        start(config)
        write(folder / "settings.json", json.dumps(config, indent=2))
    except BaseException:
        if started:
            subprocess.run(
                ["systemctl", "disable", "--now", *units(config)], check=False, stdout=LOG, stderr=LOG
            )
        archive(config, folder)
        raise
    print(paint(f"  ✓  {name} is running. Add a customer in the panel.", 92))


def archive(config, folder):
    target = Path("/var/backups/fusionpanel") / (config["name"] + "-" + str(time.time_ns()))
    target.mkdir(parents=True, mode=0o700)
    ownership.record("snapshots", target.name)
    for path in files(config):
        if path.exists():
            shutil.move(path, target / path.name)
    shutil.move(folder, target / "data")
    run("systemctl", "daemon-reload")
    print("     Saved service configuration in", target)


def edit(config):
    changed = copy.deepcopy(config)
    for item in changed["listeners"]:
        if item["transport"] == "udp" and config["name"] == "TrustTunnel":
            item["port"] = changed["listeners"][0]["port"]
            continue
        both = config["name"] == "TrustTunnel"
        kinds = ("tcp", "udp") if both else (item["transport"],)
        while True:
            value = number("/".join(kinds).upper() + " port", item["port"], 1, 65535)
            if value == item["port"] or available_port(value, kinds):
                item["port"] = value
                break
            print("     Port already in use.")
        if "subnet" in item:
            used = networks()
            original = item["subnet"]
            if ask("Change subnet " + original + "? [y/N]", "n").lower() == "y":
                used.extend(ipaddress.ip_network(i["subnet"]) for i in changed["listeners"])
                item["subnet"] = subnet("Subnet", 7, used)
    if "servers" in changed and ask("Change DNS? [y/N]", "n").lower() == "y":
        changed.update(dns())
    if "mtu" in changed:
        changed["mtu"] = number("MTU", changed["mtu"], 1280, 1500)
    review(changed)
    return changed


def reconfigure(previous, config, refresh):
    name = config["name"]
    folder = ROOT / name
    running = active(previous)
    snapshot = Path("/var/backups/fusionpanel") / (name + "-" + str(time.time_ns()))
    snapshot.mkdir(mode=0o700, parents=True)
    ownership.record("snapshots", snapshot.name)
    shutil.copytree(folder, snapshot / "settings")
    saved = {path: path.read_bytes() for path in files(previous) if path.exists()}
    for path, data in saved.items():
        (snapshot / path.name).write_bytes(data)
    print("     Backup:", snapshot)
    run("systemctl", "stop", *units(previous))
    try:
        ADAPTERS[name](config, folder, refresh=refresh)
        start(config)
        write(folder / "settings.json", json.dumps(config, indent=2))
    except BaseException:
        run("systemctl", "stop", *units(config))
        for path, data in saved.items():
            path.write_bytes(data)
        run("systemctl", "daemon-reload")
        if running:
            start(previous)
        raise


def remove_service(config):
    run("systemctl", "disable", "--now", *units(config))
    for path in files(config):
        path.unlink(missing_ok=True)
    shutil.rmtree(ROOT / config["name"])
    run("systemctl", "daemon-reload")


def manage(config):
    review(config)
    action = choose(
        "Service action",
        [
            "Start",
            "Stop",
            "Restart",
            "Change settings",
            "Update to supported build",
            "View recent logs",
            "Repair",
            "Uninstall",
            "Back",
        ],
    )
    if action == 9:
        return
    if action == 6:
        args = [arg for unit in units(config) for arg in ("-u", unit)]
        subprocess.run(["journalctl", "--no-pager", "-n", "25", *args], check=True)
        return
    changed = edit(config) if action == 4 else config
    if action in (4, 5, 7):
        print("     The selected service will be restarted.")
    if ask("Are you sure?", "y/N").lower() not in ("y", "yes"):
        print("\n     Cancelled.")
        return
    if action in (2, 3):
        run("systemctl", "disable", "--now", *units(config))
    if action == 8:
        remove_service(config)
    if action in (1, 3):
        start(config)
    if action in (4, 5, 7):
        reconfigure(config, changed, action in (5, 7))
    print(paint("  ✓  Service change complete.", 92))


def menu(action):
    configs = {config["name"]: config for config in configurations()}
    if action == "status":
        print(paint("\n  ◆  VPN services", 95))
        for name in SERVICES:
            state = "Not installed"
            if name in configs:
                state = (
                    paint("Running", 92)
                    if active(configs[name]) and listening(configs[name])
                    else paint("Stopped or unhealthy", 93)
                )
            print(f"     {name:17} {state}")
        return
    if action == "options":
        for idx, name in enumerate(SERVICES, 1):
            verb = "Manage" if name in configs else "Install"
            print(f"     {paint(f'[{idx}]', 93)}  {verb} {name}")
        return
    name = SERVICES[int(action) - 1]
    if name in configs:
        manage(configs[name])
        return
    while True:
        config = wizard(name)
        review(config)
        result = choose("Select an option", ["Start installation", "Edit configuration", "Cancel"])
        if result == 3:
            return
        if result == 1:
            install(config)
            return


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if sys.argv[1] == "remove-managed":
            # Invoked by maintenance.sh while holding the installation lock.
            for service in list(configurations()):
                remove_service(service)
        elif sys.argv[1] in ("options", "status"):
            menu(sys.argv[1])
        else:
            with open("/run/fusionpanel-install.lock", "a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                Path("/var/log/fusionpanel").mkdir(mode=0o700, exist_ok=True)
                with tempfile.NamedTemporaryFile(
                    dir="/var/log/fusionpanel", prefix="vpn.", delete=False
                ) as log:
                    LOG = log
                    menu(sys.argv[1])
    except (Back, KeyboardInterrupt, EOFError):
        print("     Cancelled.")
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(
            paint(
                "  !  " + (str(exc) if isinstance(exc, ValueError) else "Service operation failed."), 91
            )
        )
        if LOG:
            print("     Diagnostics:", LOG.name)
        sys.exit(1)
