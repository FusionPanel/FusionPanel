"""Operator-managed public addresses. No operations on the relay or local listener."""

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext_lazy as _
from django.views.decorators.http import require_POST

from vpn.addresses import hostname

from .models import AccessPoint
from .services import log
from .views import operator


class ConnectionForm(forms.Form):
    endpoint = forms.ChoiceField(label=_("Service"), choices=AccessPoint.Endpoint.choices)
    name = forms.CharField(label=_("Connection name"), max_length=64, help_text=_("Example: Tehran 1"))
    mode = forms.ChoiceField(
        label=_("Connection type"),
        choices=[
            ("only", _("Tunneled Connection · Iran only")),
            ("both", _("Tunneled Connection · Keep other options")),
            ("direct", _("Direct Connection · Kharej")),
        ],
        help_text=_("Iran only hides all direct downloads for this service, including other ports."),
    )
    host = forms.CharField(
        label=_("Public address"),
        max_length=253,
        help_text=_("Enter the Iran address for a tunnel. Example: iran.example.com or 192.0.2.10"),
        widget=forms.TextInput(attrs={"dir": "ltr"}),
    )
    port = forms.IntegerField(
        label=_("Public port"),
        min_value=1,
        max_value=65535,
        help_text=_("Enter the port customers connect to. It can differ from the VPN server port."),
    )
    preferred = forms.BooleanField(label=_("Make this the default"), initial=True, required=False)

    def __init__(self, *args, point=None, **kwargs):
        self.point = point
        if point:
            kwargs["initial"] = {
                "endpoint": point.endpoint,
                "name": point.name,
                "host": point.host,
                "port": point.port,
                "preferred": point.preferred,
                "mode": "both" if point.tunnel else "direct",
            }
        super().__init__(*args, **kwargs)
        if point:
            self.fields["endpoint"].disabled = True

    def clean_host(self):
        try:
            return hostname(self.cleaned_data["host"])
        except ValueError as exc:
            raise ValidationError(
                _("Enter a hostname or IP address without a port or https://.")
            ) from exc

    def clean(self):
        data = super().clean()
        if self.errors:
            return data
        others = AccessPoint.objects.filter(endpoint=data["endpoint"])
        if self.point:
            others = others.exclude(pk=self.point.pk)
        if others.filter(name__iexact=data["name"]).exists():
            self.add_error("name", _("This name is already in use."))
        if others.filter(host=data["host"], port=data["port"]).exists():
            self.add_error("host", _("This address and port are already in use for this service."))
        return data


def endpoints_for(endpoint):
    if endpoint in (AccessPoint.Endpoint.TCP, AccessPoint.Endpoint.UDP):
        return [AccessPoint.Endpoint.TCP, AccessPoint.Endpoint.UDP]
    return [endpoint]


def make_default(point):
    AccessPoint.objects.filter(endpoint=point.endpoint, preferred=True).exclude(pk=point.pk).update(
        preferred=False
    )
    point.enabled = point.preferred = True


def repair_defaults():
    for endpoint in AccessPoint.Endpoint.values:
        available = AccessPoint.objects.filter(endpoint=endpoint, enabled=True)
        if not available.filter(preferred=True).exists() and (first := available.first()):
            first.preferred = True
            first.save(update_fields=["preferred"])


def save_point(actor, form):
    values = form.cleaned_data
    point = form.point or AccessPoint(endpoint=values["endpoint"])
    point.name, point.host, point.port = values["name"], values["host"], values["port"]
    point.tunnel = values["mode"] != "direct"
    point.enabled = True
    if values["mode"] == "only":
        AccessPoint.objects.filter(endpoint__in=endpoints_for(point.endpoint), tunnel=False).update(
            enabled=False, preferred=False
        )
    if values["preferred"]:
        make_default(point)
    else:
        point.preferred = False
    point.save()
    repair_defaults()
    log(actor, point, "edit" if form.point else "create")
    return point


def lock_points():
    # Lock in stable order across transports before changing a service default.
    list(AccessPoint.objects.select_for_update().order_by("pk").values_list("pk", flat=True))


@operator
@transaction.atomic
def connections(request, pk=None):
    if request.method == "POST":
        lock_points()
    point = get_object_or_404(AccessPoint, pk=pk, automatic=False) if pk else None
    form = ConnectionForm(request.POST if request.method == "POST" else None, point=point)
    if form.is_valid():
        save_point(request.user, form)
        return redirect("connections")
    return render(
        request,
        "customers/connections.html",
        {"form": form, "point": point, "points": AccessPoint.objects.all()},
    )


@operator
@require_POST
@transaction.atomic
def toggle(request, pk):
    lock_points()
    point = get_object_or_404(AccessPoint, pk=pk)
    action = request.POST.get("action")
    if action == "default":
        make_default(point)
    elif action in ("enable", "disable"):
        point.enabled = action == "enable"
        if not point.enabled:
            point.preferred = False
    else:
        return redirect("connections")
    point.save()
    repair_defaults()
    log(request.user, point, action)
    return redirect("connections")
