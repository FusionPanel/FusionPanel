"""Record changes under the install lock. Never infer ownership from a package name alone."""

import hashlib
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
from pathlib import Path

STATE = Path("/var/lib/fusionpanel/ownership.json")
PG_CONFIG = Path("/etc/postgresql/18/main")
BACKUPS = Path("/var/backups/fusionpanel")
RENEWALS = Path("/etc/letsencrypt/renewal")
ENV = dict(os.environ, LC_ALL="C", DEBIAN_FRONTEND="noninteractive")


def run(*args, check=True):
    return subprocess.run(args, env=ENV, text=True, capture_output=True, check=check).stdout.strip()


def load():
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def save(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    with os.fdopen(
        os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), "w"
    ) as stream:
        json.dump(state, stream, sort_keys=True)
    tmp.replace(STATE)


def record(key, value):
    state = load()
    if value not in state.setdefault(key, []):
        state[key].append(value)
        save(state)


def initialize():
    if STATE.exists():
        return
    # Capture only once, before installing or enabling services.
    services = {}
    for unit in ("nginx", "postgresql", "certbot.timer"):
        enabled = run("systemctl", "is-enabled", unit, check=False)
        if enabled in {"enabled", "disabled"}:
            services[unit] = [enabled, run("systemctl", "is-active", unit, check=False)]
    save({"services": services, "packages": [], "automatic": []})


def installed():
    rows = run("dpkg-query", "-W", "-f=${Package} ${db:Status-Status}\\n")
    return {row.split()[0] for row in rows.splitlines() if row.endswith(" installed")}


def planned(text, actions):
    return {line.split()[1].split(":")[0] for line in text.splitlines() if line.startswith(actions)}


def install_packages(packages):
    before = installed()
    missing = [name for name in packages if name not in before]
    if "openvpn" in packages and "openvpn" not in missing:
        missing.append("openvpn")
    if not missing:
        return
    args = ("install", "--no-install-recommends", *missing)
    additions = planned(run("apt-get", "-s", *args), "Inst ") - before
    new_cluster = not any(Path("/etc/postgresql").glob("*/*")) and not any(
        Path("/var/lib/postgresql").glob("*/*")
    )
    try:
        subprocess.run(["apt-get", "-o", "APT::Status-Fd=1", "-y", *args], check=True, env=ENV)
    finally:
        added = additions & installed()
        state = load()
        state["packages"] = sorted(set(state.get("packages", [])) | added)
        auto = set(run("apt-mark", "showauto").splitlines())
        state["automatic"] = sorted(set(state.get("automatic", [])) | (added & auto))
        save(state)
    if new_cluster and "postgresql-18" in added and not state.get("cluster"):
        fingerprint = cluster_fingerprint()
        if fingerprint:
            state["cluster"] = fingerprint
            save(state)


def sql(query):
    return run("runuser", "-u", "postgres", "--", "psql", "-XAt", "-d", "postgres", "-c", query)


def cluster_fingerprint():
    # Ubuntu's server package purge deletes entire clusters. Never allow that
    # if an additional cluster, role, database or user object has appeared.
    if run("pg_lsclusters", "--no-header").split()[:4] != ["18", "main", "5432", "online"]:
        return None
    if len(run("pg_lsclusters", "--no-header").splitlines()) != 1:
        return None
    if sql("""SELECT 1 WHERE EXISTS (SELECT FROM pg_database WHERE datname NOT IN
                ('template0','template1','postgres'))
            OR EXISTS (SELECT FROM pg_roles WHERE rolname != 'postgres' AND rolname !~ '^pg_')
            OR EXISTS (SELECT FROM pg_stat_activity WHERE backend_type='client backend'
                       AND pid != pg_backend_pid())
            OR EXISTS (SELECT FROM pg_replication_slots)
            OR EXISTS (SELECT FROM pg_largeobject_metadata)"""):
        return None
    schema = run("runuser", "-u", "postgres", "--", "pg_dumpall", "--schema-only", "--no-role-passwords")
    lines = [
        line
        for line in schema.splitlines()
        if not line.startswith(("\\restrict ", "\\unrestrict ", "--"))
    ]
    digest = hashlib.sha256("\n".join(lines).encode())
    digest.update(sql("SELECT system_identifier FROM pg_control_system()").encode())
    for path in sorted(PG_CONFIG.rglob("*")):
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def firewall(port, remove=False):
    port = int(port)
    tag = "FusionPanel ACME" if port == 80 else "FusionPanel HTTPS"
    rules = run("ufw", "show", "added").splitlines()
    exact = f"ufw allow {port}/tcp comment '{tag}'"
    if remove:
        if exact in rules and port in load().get("ports", []):
            run("ufw", "--force", "delete", "allow", f"{port}/tcp", "comment", tag)
    elif not any(re.match(rf"^ufw allow {port}(/tcp)?( |$)", line) for line in rules):
        run("ufw", "allow", f"{port}/tcp", "comment", tag)
        record("ports", port)


def cleanup_certificates(state, nginx_private):
    if not nginx_private:
        return
    for name in state.get("certificates", []):
        if not re.fullmatch(r"fusionpanel-[a-z0-9.-]+|fp-trusttunnel", name):
            raise ValueError("Unexpected certificate name")
        if (RENEWALS / f"{name}.conf").exists():
            run("certbot", "delete", "--non-interactive", "--cert-name", name)


def removal_plan(state, private):
    candidates = set(state.get("packages", [])) & installed()
    # A package the operator explicitly adopted no longer belongs to us.
    automatic = set(run("apt-mark", "showauto").splitlines())
    candidates -= set(state.get("automatic", [])) - automatic
    for prefix, ok in private.items():
        if not ok:
            candidates = {name for name in candidates if not name.startswith(prefix)}

    # If a shared library would pull in other applications, split the
    # request and keep the safe subset. Simulate each cumulative plan.
    def extend(safe, pending):
        if not pending:
            return safe
        requested = safe | set(pending)
        plan = run("apt-get", "-s", "purge", *sorted(requested))
        affected = planned(plan, ("Remv ", "Purg "))
        if affected <= candidates and not planned(plan, "Inst "):
            return requested
        if len(pending) == 1:
            return safe
        middle = len(pending) // 2
        return extend(extend(safe, pending[:middle]), pending[middle:])

    return sorted(extend(set(), sorted(candidates)))


def cleanup(nginx_private):
    state = load()
    if not state:
        return
    for port in state.get("ports", []):
        firewall(port, remove=True)
    cleanup_certificates(state, nginx_private)
    if state.get("roles") and shutil.which("psql"):
        oid = sql("SELECT oid FROM pg_roles WHERE rolname='fusionpanel'")
        if oid and oid in state["roles"]:
            run("runuser", "-u", "postgres", "--", "dropuser", "fusionpanel")
    if state.get("users"):
        try:
            user = pwd.getpwnam("fusionpanel")
        except KeyError:
            pass
        else:
            if str(user.pw_uid) in state["users"] and user.pw_shell == "/usr/sbin/nologin":
                run("userdel", "fusionpanel")

    state.pop("roles", None)
    save(state)
    private = {
        "nginx": nginx_private,
        "postgresql": bool(state.get("cluster"))
        and shutil.which("pg_lsclusters")
        and state["cluster"] == cluster_fingerprint(),
        "certbot": not any(RENEWALS.glob("*.conf")),
        "openvpn": not any(Path("/etc/openvpn").rglob("*.conf")),
        "amneziawg": not any(Path("/etc/amnezia").rglob("*.conf")),
    }
    for unit, (enabled, active) in state.get("services", {}).items():
        if unit == "nginx" and not nginx_private:
            continue
        if unit == "certbot.timer" and not private["certbot"]:
            continue
        if active == "inactive":
            run("systemctl", "stop", unit)
        if enabled == "disabled":
            run("systemctl", "disable", unit)
    if state.get("packages"):
        packages = removal_plan(state, private)
        if packages:
            run("apt-get", "-y", "purge", *packages)
    for name in state.get("snapshots", []):
        if re.fullmatch(r"\d{8}T\d{6}Z|(OpenVPN|AmneziaWG|TrustTunnel)-\d+", name):
            path = BACKUPS / name
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
    STATE.unlink()


def main():
    os.umask(0o022)
    action, *args = sys.argv[1:]
    if action == "init":
        initialize()
    elif action == "install":
        install_packages(args)
    elif action == "record":
        record(*args)
    elif action == "allow":
        firewall(args[0])
    elif action == "close":
        firewall(args[0], remove=True)
    elif action == "cleanup":
        cleanup(args == ["private"])
    else:
        raise SystemExit("Unknown installer action")


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError, ValueError) as exc:
        if isinstance(exc, subprocess.CalledProcessError) and exc.stderr and sys.argv[1] != "cleanup":
            print(exc.stderr, file=sys.stderr)
        sys.exit(
            "Could not finish setup. Please try again."
            if sys.argv[1] != "cleanup"
            else "Could not finish removal. Select Uninstall again."
        )
