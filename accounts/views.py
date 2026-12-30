import os

from django.contrib.auth.decorators import user_passes_test
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.views import LoginView
from django.core.exceptions import ValidationError
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from customers.models import Customer, Device, Plan
from customers.reports import weekly
from vpn.status import SERVICES, State, snapshot

from .models import PanelUser


def is_operator(user):
    return user.is_active and user.is_superuser


class OperatorForm(AuthenticationForm):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not is_operator(user):
            raise ValidationError(_("Invalid username or password."))


class OperatorLogin(LoginView):
    authentication_form = OperatorForm
    template_name = "login.html"


@never_cache
@user_passes_test(is_operator)
def dashboard(request):
    states = snapshot()
    labels = {
        State.RUNNING: _("Running"),
        State.INACTIVE: _("Inactive"),
        State.FAILED: _("Failed"),
        State.STARTING: _("Starting"),
        State.STOPPING: _("Stopping"),
        State.UNKNOWN: _("Unknown"),
    }
    return render(
        request,
        "dashboard.html",
        {
            "services": [
                (SERVICES[key], state.value, labels[state]) for key, state in (states or {}).items()
            ],
            "customers": Customer.objects.count(),
            "traffic": weekly(),
            "devices": Device.objects.count(),
            "plans": Plan.objects.count(),
            "operators": PanelUser.objects.filter(is_active=True, is_superuser=True).count(),
            "revision": os.environ.get("FUSION_REVISION", "")[:10],
            "channel": os.environ.get("FUSION_CHANNEL", ""),
        },
    )


@never_cache
@api_view(["GET"])
def service_status(request):
    if not is_operator(request.user):
        raise PermissionDenied
    states = snapshot()
    if states is None:
        return Response({"detail": "Status unavailable."}, status=503)
    return Response({"services": states})
