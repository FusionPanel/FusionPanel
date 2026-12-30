from django.urls import path
from django.views.i18n import set_language
from rest_framework.decorators import api_view
from rest_framework.response import Response


@api_view(["GET"])
def api_root(request):
    return Response({"version": "v1"})


urlpatterns = [
    path("api/v1/", api_root, name="api-root"),
    path("i18n/setlang/", set_language, name="set_language"),
]
