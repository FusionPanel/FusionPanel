"""A link identifies the customer. Only an authenticated portal session grants access."""

import io
import uuid
from datetime import timedelta

import segno
from django.contrib.auth.hashers import check_password
from django.contrib.auth.password_validation import validate_password
from django.contrib.sessions.backends.db import SessionStore
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, HttpResponse
from django.middleware.csrf import rotate_token
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from vpn.status import State, snapshot

from . import configs
from .access import address, initial_password, set_master
from .models import GIB, Customer, Portal, download_options
from .profiles import download
from .reports import weekly
from .services import log
from .views import detail, operator

COOKIE = "__Host-fusion-client"
LIFETIME = 12 * 3600


def authorized(session, portal):
    return session.get("portal") == str(portal.link) and session.get("version") == str(portal.version)


def signed_in(request, portal, session):
    session.flush()
    rotate_token(request)
    session["portal"] = str(portal.link)
    session["version"] = str(portal.version)
    session.set_expiry(LIFETIME)
    session.create()
    response = redirect("client", link=portal.link)
    response.set_cookie(
        COOKIE, session.session_key, secure=True, httponly=True, samesite="Lax", max_age=LIFETIME
    )
    return response


def screen(request, portal, authenticated, error=None, status=200):
    context = {"portal_page": True, "signed_in": authenticated, "portal": portal, "error": error}
    if authenticated:
        user = portal.customer
        used = user.uploaded + user.downloaded
        quota = user.quota_gib * GIB if user.quota_gib else None
        active = user.state in ("enabled", "waiting")
        states = (snapshot() or {}) if active else {}
        exports = configs.available(user, states)
        context.update(
            customer=user,
            traffic=weekly(user),
            used=used,
            quota=quota,
            remaining=max(0, quota - used) if quota else None,
            active=active,
            exports=exports,
            awg_ready=any(row[0] == "amneziawg" for row in exports),
            tt_ready=any(row[0] == "trusttunnel" for row in exports),
            transports=download_options(
                [
                    kind
                    for kind in ("udp", "tcp")
                    if user.openvpn
                    and user.vpn_password
                    and states.get("openvpn_" + kind) == State.RUNNING
                ]
            ),
        )
    response = render(request, "customers/portal.html", context, status=status)
    response["Referrer-Policy"] = "strict-origin"
    response["X-Robots-Tag"] = "noindex, nofollow"
    return response


def verify(portal, secret):
    now = timezone.now()
    if not portal.window or now - portal.window >= timedelta(minutes=5):
        portal.window = now
        portal.failures = 0
    if portal.failures >= 5:
        return 429
    valid = bool(portal.password and 0 < len(secret) <= 128 and check_password(secret, portal.password))
    portal.failures = 0 if valid else portal.failures + 1
    portal.save(update_fields=["window", "failures"])
    return 200 if valid else 403


@never_cache
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters()
@transaction.atomic
def client(request, link):
    portals = Portal.objects
    if request.method == "POST":
        portals = portals.select_for_update()
    portal = get_object_or_404(portals, link=link)
    session = SessionStore(request.COOKIES.get(COOKIE))
    authenticated = authorized(session, portal)
    if request.method == "GET":
        return screen(request, portal, authenticated)
    action = request.POST.get("action")
    if action == "logout" and authenticated:
        session.flush()
        response = redirect("client", link=link)
        response.delete_cookie(COOKIE)
        return response
    if action not in ("login", "change") or (action == "change" and not authenticated):
        raise Http404
    code = verify(portal, request.POST.get("password", ""))
    if code != 200:
        message = (
            _("Too many attempts. Try again in five minutes.")
            if code == 429
            else _("Incorrect master password.")
        )
        return screen(request, portal, authenticated, message, code)
    if action == "change":
        secret = request.POST.get("new", "")
        if secret != request.POST.get("confirm"):
            return screen(request, portal, True, _("Passwords do not match."), 400)
        if (
            not 12 <= len(secret) <= 128
            or secret == request.POST.get("password")
            or check_password(secret, portal.customer.vpn_password)
        ):
            return screen(
                request,
                portal,
                True,
                _("Use 12 to 128 characters and choose a different password."),
                400,
            )
        try:
            validate_password(secret)
        except ValidationError as exc:
            return screen(request, portal, True, exc.messages[0], 400)
        set_master(portal, secret)
        log(None, portal.customer, "master_change")
    return signed_in(request, portal, session)


@never_cache
@require_POST
@transaction.atomic
def device(request, link, device_id):
    user = get_object_or_404(Customer.objects.select_for_update(), portal__link=link)
    portal = get_object_or_404(Portal.objects.select_for_update(), customer=user, link=link)
    if not authorized(SessionStore(request.COOKIES.get(COOKIE)), portal):
        return redirect("client", link=link)
    item = get_object_or_404(user.devices.select_for_update(), pk=device_id)
    if protocol := request.POST.get("protocol"):
        result = configs.download(
            request, user, item, protocol, request.POST.get("point"), snapshot() or {}
        )
    else:
        result = download(user, item, request.POST.get("transport"), None, request.POST.get("point"))
    if isinstance(result, str):
        return screen(request, portal, True, result, 400)
    return result


@never_cache
@require_GET
def code(request, link):
    portal = get_object_or_404(Portal, link=link)
    if not authorized(SessionStore(request.COOKIES.get(COOKIE)), portal):
        raise Http404
    url = address(request, portal)
    if device_id := request.GET.get("device"):
        try:
            device_id = uuid.UUID(device_id)
        except ValueError as exc:
            raise Http404 from exc
        get_object_or_404(portal.customer.devices, pk=device_id)
        url += f"#device-{device_id}"
    buffer = io.BytesIO()
    segno.make_qr(url).save(buffer, kind="png", scale=5)
    return HttpResponse(buffer.getvalue(), content_type="image/png")


@operator
@require_POST
@transaction.atomic
def manage(request, pk):
    user = get_object_or_404(Customer.objects.select_for_update(), pk=pk)
    portal = Portal.objects.select_for_update().get(customer=user)
    if request.POST.get("action") == "rotate":
        portal.link = uuid.uuid4()
        portal.version = uuid.uuid4()
        portal.save(update_fields=["link", "version"])
        log(request.user, user, "rotate_link")
        return redirect("customer", pk=pk)
    if request.POST.get("action") == "reset":
        secret = initial_password(portal)
        log(request.user, user, "master_reset")
        return detail(request, user, secret=secret)
    raise Http404
