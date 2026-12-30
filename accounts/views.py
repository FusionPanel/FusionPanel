import os

from django.contrib.auth.decorators import user_passes_test
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.views import LoginView
from django.core.exceptions import ValidationError
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache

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
    return render(request, "dashboard.html", {
        "operators": PanelUser.objects.filter(is_active=True, is_superuser=True).count(),
        "revision": os.environ.get("FUSION_REVISION", "")[:10],
        "channel": os.environ.get("FUSION_CHANNEL", ""),
    })
