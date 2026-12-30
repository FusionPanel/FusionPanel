from django.contrib.auth.views import LogoutView
from django.urls import include, path
from django.views.i18n import set_language
from rest_framework.decorators import api_view
from rest_framework.response import Response

from accounts.views import OperatorLogin, dashboard, service_status


@api_view(["GET"])
def api_root(request):
    return Response({"version": "v1"})


urlpatterns = [
    path("", include("customers.urls")),
    path("", dashboard, name="dashboard"),
    path("login/", OperatorLogin.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("api/v1/", api_root, name="api-root"),
    path("api/v1/services/", service_status, name="service-status"),
    path("i18n/setlang/", set_language, name="set_language"),
]
