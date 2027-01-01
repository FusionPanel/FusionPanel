"""The service manager invokes this command as the unprivileged panel account."""

import json
import sys
import uuid

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from customers.configs import reveal
from customers.models import Customer, Peer
from customers.services import account


def record(device, protocol, sample):
    if not sample:
        return
    generation, up, down, connected = sample
    if connected or up or down:
        Customer.objects.filter(pk=device.customer_id, first_use=None).update(first_use=timezone.now())
    if up or down:
        account(device.pk, protocol, uuid.UUID(generation), up, down)


@transaction.atomic
def snapshot(samples):
    peers = {}
    clients = {}
    # Apply both protocols' usage before granting either protocol access.
    awg = samples.get("amneziawg", {})
    tt = samples.get("trusttunnel", {})
    if awg:
        for peer in (
            Peer.objects.select_related("device")
            .filter(public_key__in=awg)
            .order_by("device__customer_id")
        ):
            record(peer.device, "amneziawg", awg[peer.public_key])
    if tt:
        for user in Customer.objects.filter(username__in=tt).order_by("pk").prefetch_related("devices"):
            # TrustTunnel reports one aggregate per customer. Keep a stable counter owner.
            device = min(user.devices.all(), key=lambda d: d.created_at, default=None)
            if device:
                record(device, "trusttunnel", tt[user.username])
    if "amneziawg" in samples:
        for peer in Peer.objects.select_related("device__customer").filter(
            device__enabled=True, device__customer__enabled=True, device__customer__amneziawg=True
        ):
            if peer.device.customer.state in ("enabled", "waiting"):
                peers[peer.public_key] = peer.slot
    if "trusttunnel" in samples:
        eligible = (
            Customer.objects.filter(enabled=True, trusttunnel=True, devices__enabled=True)
            .exclude(tunnel_password="")
            .distinct()
        )
        for user in eligible:
            if user.state in ("enabled", "waiting"):
                clients[user.username] = reveal(user.pk, user.tunnel_password)
    return {"peers": peers, "clients": clients}


class Command(BaseCommand):
    requires_system_checks = ()

    def handle(self, *args, **kwargs):
        return json.dumps(snapshot(json.load(sys.stdin)))
