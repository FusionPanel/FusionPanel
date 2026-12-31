import secrets
import uuid

from django.contrib.auth.hashers import make_password
from django.urls import reverse


def address(request, portal):
    return request.build_absolute_uri(reverse("client", args=[portal.link]))


def set_master(portal, password):
    portal.password = make_password(password)
    portal.version = uuid.uuid4()
    portal.failures = 0
    portal.window = None
    portal.save(update_fields=["password", "version", "failures", "window"])


def initial_password(portal):
    secret = secrets.token_urlsafe(15)
    set_master(portal, secret)
    return secret
