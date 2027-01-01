import socket
import uuid

from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.utils.translation import gettext as _
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from vpn.addresses import advertise_openvpn
from vpn.status import peer_uid, receive

from .configs import seal
from .models import AccessPoint, Customer, DeviceProfile
from .services import log
from .views import detail, operator


def request_profile(identity, transport):
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(3)
        conn.connect("/run/fusionpanel-issue.sock")
        if peer_uid(conn) != 0:
            raise ValueError
        conn.sendall(f"{identity.hex}:{transport}".encode())
        conn.shutdown(socket.SHUT_WR)
        profile = receive(conn, 32768)
        if not profile.startswith(b"client\n") or not profile.endswith(b"</key>\n"):
            raise ValueError
        return profile


@operator
@require_POST
@sensitive_post_parameters("password", "confirm")
@transaction.atomic
def password(request, pk):
    customer = get_object_or_404(Customer.objects.select_for_update(), pk=pk)
    secret = request.POST.get("password", "")
    if (
        not 12 <= len(secret) <= 128
        or not secret.isascii()
        or not secret.isprintable()
        or secret != secret.strip()
        or secret.isdigit()
        or secret.lower() == customer.username
    ):
        return detail(
            request, customer, error=_("Use 12 to 128 English characters. Include a letter or symbol.")
        )
    if secret != request.POST.get("confirm"):
        return detail(request, customer, error=_("Passwords do not match."))
    customer.vpn_password = make_password(secret)
    customer.tunnel_password = seal(customer.pk, secret) if customer.trusttunnel else ""
    customer.password_version = uuid.uuid4()
    customer.save(update_fields=["vpn_password", "password_version", "tunnel_password"])
    log(request.user, customer, "set_password")
    return redirect("customer", pk=pk)


@operator
@require_POST
@transaction.atomic
def profile(request, pk, device_id):
    user = get_object_or_404(Customer.objects.select_for_update(), pk=pk)
    device = get_object_or_404(user.devices.select_for_update(), pk=device_id)
    transport = request.POST.get("transport")
    if transport == "revoke":
        device.profiles.all().delete()
        device.certificate = None
        device.save(update_fields=["certificate"])
        log(request.user, device, "revoke_certificate")
        return redirect("customer", pk=pk)
    result = download(user, device, transport, request.user, request.POST.get("point"))
    if isinstance(result, str):
        return detail(request, user, error=result)
    return result


def download(user, device, transport, actor, point_id=None):
    if (
        transport not in ("tcp", "udp")
        or not user.openvpn
        or user.state not in ("enabled", "waiting")
        or not user.vpn_password
        or not device.enabled
    ):
        return _("Enable OpenVPN and set a VPN password first.")
    try:
        lookup = {"pk": uuid.UUID(point_id)} if point_id is not None else {"preferred": True}
        point = AccessPoint.objects.select_for_update().get(
            endpoint="openvpn_" + transport, enabled=True, **lookup
        )
    except (ValueError, AccessPoint.DoesNotExist):
        return _("This connection is unavailable. Please choose another.")
    if not cache.add(f"profile:{device.pk}:{point.pk}", True, timeout=3):
        return _("Wait a few seconds and try again.")
    identity = uuid.uuid4()
    try:
        payload = request_profile(identity, transport)
        if not point.automatic:
            payload = advertise_openvpn(payload, point.host, point.port)
    except (OSError, ValueError):
        return _("Could not create the file. Check that this OpenVPN option is installed.")
    DeviceProfile.objects.update_or_create(
        device=device, point=point, defaults={"certificate": identity}
    )
    device.certificate = identity
    device.save(update_fields=["certificate"])
    log(actor, device, "issue_" + transport)
    response = HttpResponse(payload, content_type="application/x-openvpn-profile")
    suffix = "" if point.automatic else "-" + point.pk.hex[:8]
    response["Content-Disposition"] = (
        f'attachment; filename="fusionpanel-{device.pk.hex[:12]}-{transport}{suffix}.ovpn"'
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response
