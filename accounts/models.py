from django.contrib.auth.models import AbstractUser


class PanelUser(AbstractUser):
    """Panel authentication only. VPN identities and secrets belong elsewhere."""

    REQUIRED_FIELDS = []
