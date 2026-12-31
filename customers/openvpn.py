"""Local OpenVPN management protocol. Only numeric IDs enter commands."""

import re
import select
import time
import uuid
from dataclasses import dataclass

from django.contrib.auth.hashers import check_password
from django.db import transaction
from django.utils import timezone

from .models import Customer, Device, Session
from .services import account, end_session, start_session


@dataclass
class Login:
    device: uuid.UUID
    certificate: uuid.UUID
    version: uuid.UUID
    session: uuid.UUID
    username: str
    started: float
    established: bool = False
    closing: bool = False


def allowed(device, login):
    user = device.customer
    return (
        device.enabled
        and user.openvpn
        and user.state in ("enabled", "waiting")
        and (
            device.certificate == login.certificate
            or any(p.certificate == login.certificate for p in device.profiles.all())
        )
        and user.password_version == login.version
        and user.username == login.username
    )


def authenticate(env):
    cn = env.get("common_name", "")
    if not re.fullmatch("[0-9a-f]{32}", cn):
        return None
    identity = uuid.UUID(hex=cn)
    devices = Device.objects.select_related("customer")
    device = devices.filter(certificate=identity).first()
    if not device:
        device = devices.filter(profiles__certificate=identity).first()
    if not device:
        return None
    user = device.customer
    login = Login(
        device.pk,
        identity,
        user.password_version,
        uuid.uuid4(),
        env.get("username"),
        time.monotonic(),
    )
    password = env.get("password", "")
    if (
        allowed(device, login)
        and user.vpn_password
        and 0 < len(password) <= 128
        and check_password(password, user.vpn_password)
    ):
        return login
    return None


@transaction.atomic
def admit(login, listener, reserve):
    device = Device.objects.get(pk=login.device)
    user = Customer.objects.select_for_update().get(pk=device.customer_id)
    device.refresh_from_db()
    device.customer = user
    if not allowed(device, login):
        return False
    if reserve:
        return start_session(login.device, "openvpn", login.session, listener, reserve=True)
    if not Session.objects.filter(pk=login.session, ended_at=None).exists():
        return False
    if not user.first_use:
        user.first_use = timezone.now()
        user.save(update_fields=["first_use"])
    return True


class Monitor:
    def __init__(self, listener, conn):
        self.listener = listener
        self.conn = conn
        self.clients = {}
        self.event = None
        self.env = {}

    def send(self, command):
        self.conn.sendall((command + "\n").encode())

    def kill(self, cid):
        self.clients[cid].closing = True
        self.send(f"client-kill {cid}")

    def inspect(self):
        if not self.clients:
            return
        devices = (
            Device.objects.select_related("customer")
            .prefetch_related("profiles")
            .in_bulk([v.device for v in self.clients.values()])
        )
        for cid, login in list(self.clients.items()):
            device = devices.get(login.device)
            if (
                login.closing
                or not device
                or not allowed(device, login)
                or (not login.established and time.monotonic() - login.started > 60)
            ):
                self.kill(cid)

    def record(self, cid, up, down):
        login = self.clients.get(cid)
        if login and login.established:
            state = account(login.device, "openvpn", login.session, int(up), int(down))
            if state not in ("enabled", "waiting") and not login.closing:
                self.kill(cid)

    def handle(self, kind, cid, key, env):
        login = self.clients.get(cid)
        if kind in ("CONNECT", "REAUTH"):
            if key is None:
                raise ValueError
            verified = authenticate(env)
            if kind == "CONNECT" and verified and not login and admit(verified, self.listener, True):
                self.clients[cid] = verified
            elif not (
                kind == "REAUTH"
                and login
                and not login.closing
                and verified
                and verified.certificate == login.certificate
                and verified.version == login.version
            ):
                self.send(f"client-deny {cid} {key} denied")
                if login:
                    self.kill(cid)
                return
            self.send(f"client-auth-nt {cid} {key}")
        elif kind == "ESTABLISHED":
            if not login:
                self.send(f"client-kill {cid}")
                return
            if login.closing or not admit(login, self.listener, False):
                self.kill(cid)
                return
            login.established = True
        elif kind == "DISCONNECT" and login:
            login.closing = True
            if "bytes_received" in env and "bytes_sent" in env:
                self.record(cid, env["bytes_received"], env["bytes_sent"])
            end_session(login.session)
            del self.clients[cid]

    def line(self, line):
        if line.startswith(">BYTECOUNT_CLI:"):
            cid, up, down = line.split(":", 1)[1].split(",")
            self.record(int(cid), up, down)
            return
        match = re.fullmatch(r">CLIENT:(CONNECT|REAUTH|DISCONNECT|ESTABLISHED),(\d+)(?:,(\d+))?", line)
        if match:
            self.event = match.groups()
            self.env = {}
        elif self.event and line.startswith(">CLIENT:ENV,"):
            value = line[12:]
            if value == "END":
                kind, cid, key = self.event
                self.event = None
                env, self.env = self.env, {}
                self.handle(kind, int(cid), key, env)
            else:
                name, _, text = value.partition("=")
                if name in {"username", "password", "common_name", "bytes_sent", "bytes_received"}:
                    self.env[name] = text

    def cleanup(self):
        Session.objects.filter(protocol="openvpn", listener=self.listener, ended_at=None).update(
            ended_at=timezone.now()
        )

    def run(self):
        self.cleanup()
        self.conn.settimeout(3)
        self.send("bytecount 2")
        buffer = b""
        next_check = time.monotonic() + 2
        try:
            while True:
                if time.monotonic() >= next_check:
                    self.inspect()
                    next_check = time.monotonic() + 2
                if not select.select([self.conn], [], [], max(0, next_check - time.monotonic()))[0]:
                    continue
                data = self.conn.recv(8192)
                if not data:
                    return
                buffer += data
                if len(buffer) > 65536:
                    raise ValueError
                while b"\n" in buffer:
                    raw, buffer = buffer.split(b"\n", 1)
                    self.line(raw.rstrip(b"\r").decode(errors="replace"))
        finally:
            self.conn.close()
            self.cleanup()
