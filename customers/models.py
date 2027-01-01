import uuid
from datetime import timedelta

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

GIB = 1024**3
PROTOCOLS = {"openvpn": "OpenVPN", "amneziawg": "AmneziaWG", "trusttunnel": "TrustTunnel"}
positive = [MinValueValidator(1)]
days = [*positive, MaxValueValidator(36500)]


class Record(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class Policy(Record):
    openvpn = models.BooleanField("OpenVPN", default=False)
    amneziawg = models.BooleanField("AmneziaWG", default=False)
    trusttunnel = models.BooleanField("TrustTunnel", default=False)
    quota_gib = models.PositiveIntegerField(
        _("Traffic limit (GiB)"),
        null=True,
        blank=True,
        validators=positive,
        help_text=_("Leave blank for unlimited traffic. 1 GiB = 1,073,741,824 bytes."),
    )
    connections = models.PositiveIntegerField(
        _("Simultaneous connections"),
        null=True,
        blank=True,
        validators=positive,
        help_text=_("Leave blank for no limit."),
    )
    duration = models.PositiveIntegerField(
        _("Days after first use"), null=True, blank=True, validators=days
    )

    @property
    def protocols(self):
        return [label for key, label in PROTOCOLS.items() if getattr(self, key)]

    class Meta:
        abstract = True
        constraints = (
            models.CheckConstraint(
                condition=Q(openvpn=True) | Q(amneziawg=True) | Q(trusttunnel=True),
                name="%(class)s_protocol",
            ),
            models.CheckConstraint(
                condition=Q(quota_gib__gt=0, connections__gt=0, duration__gt=0), name="%(class)s_limits"
            ),
        )


class Plan(Policy):
    name = models.CharField(_("Plan name"), max_length=80, unique=True)

    class Meta(Policy.Meta):
        ordering = ("name",)

    def __str__(self):
        return self.name


class Customer(Policy):
    tunnel_password = models.TextField(default="", editable=False)
    vpn_password = models.CharField(max_length=128, default="", editable=False)
    password_version = models.UUIDField(default=uuid.uuid4, editable=False)
    username = models.CharField(
        _("VPN username"),
        max_length=64,
        unique=True,
        validators=[
            RegexValidator(
                r"\A[a-z0-9][a-z0-9_.-]*\Z",
                _(
                    "Use lowercase English letters, numbers, dots, dashes or underscores. Start with a letter or number."
                ),
            )
        ],
    )
    display_name = models.CharField(_("Display name"), max_length=100, blank=True)
    email = models.EmailField(_("Email"), blank=True)
    mobile = models.CharField(_("Mobile"), max_length=32, blank=True)
    notes = models.TextField(_("Notes"), blank=True, max_length=2000)
    plan = models.ForeignKey(
        Plan, on_delete=models.PROTECT, null=True, blank=True, verbose_name=_("Plan")
    )
    enabled = models.BooleanField(_("Enabled"), default=True)
    expires_at = models.DateTimeField(_("Expiration (UTC)"), null=True, blank=True)
    first_use = models.DateTimeField(null=True, editable=False)
    usage_period = models.UUIDField(default=uuid.uuid4, editable=False)
    uploaded = models.PositiveBigIntegerField(default=0, editable=False)
    downloaded = models.PositiveBigIntegerField(default=0, editable=False)

    class Meta(Policy.Meta):
        ordering = ("username",)
        constraints = Policy.Meta.constraints + (
            models.CheckConstraint(
                condition=Q(duration=None) | Q(expires_at=None), name="one_expiry_mode"
            ),
        )

    @property
    def deadline(self):
        if self.duration and self.first_use:
            return self.first_use + timedelta(days=self.duration)
        return self.expires_at

    def state_at(self, now):
        if not self.enabled:
            return "disabled"
        if self.deadline and self.deadline <= now:
            return "expired"
        if self.quota_gib and self.uploaded + self.downloaded >= self.quota_gib * GIB:
            return "exhausted"
        if self.duration and not self.first_use:
            return "waiting"
        return "enabled"

    @property
    def state(self):
        return self.state_at(timezone.now())

    @property
    def label(self):
        return {
            "disabled": _("Disabled"),
            "enabled": _("Enabled"),
            "expired": _("Expired"),
            "exhausted": _("Limit reached"),
            "waiting": _("Awaiting first use"),
        }[self.state]

    def __str__(self):
        return self.username


class Device(Record):
    certificate = models.UUIDField(null=True, unique=True, editable=False)
    customer = models.ForeignKey(Customer, related_name="devices", on_delete=models.PROTECT)
    name = models.CharField(_("Device name"), max_length=80)
    enabled = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)
        constraints = (
            models.UniqueConstraint(fields=["customer", "name"], name="unique_device_per_customer"),
        )


class Audit(Record):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    kind = models.CharField(max_length=24)
    target = models.UUIDField()
    action = models.CharField(max_length=24)

    class Meta:
        ordering = ("-created_at",)


class Counter(Record):
    """A generation begins with zero bytes and is never reused after a restart."""

    device = models.ForeignKey(Device, on_delete=models.PROTECT)
    protocol = models.CharField(max_length=16, choices=tuple(PROTOCOLS.items()))
    generation = models.UUIDField()
    uploaded = models.PositiveBigIntegerField(default=0)
    downloaded = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = (
            models.UniqueConstraint(
                fields=("device", "protocol", "generation"), name="one_counter_generation"
            ),
        )


class Usage(Record):
    counter = models.ForeignKey(Counter, on_delete=models.PROTECT)
    period = models.UUIDField(db_index=True)
    uploaded = models.PositiveBigIntegerField()
    downloaded = models.PositiveBigIntegerField()


class Session(Record):
    listener = models.CharField(max_length=12, blank=True, default="")
    """Adapter-issued session identity, independent of traffic counter resets."""

    device = models.ForeignKey(Device, on_delete=models.PROTECT)
    protocol = models.CharField(max_length=16, choices=tuple(PROTOCOLS.items()))
    ended_at = models.DateTimeField(null=True)

    class Meta:
        indexes = (
            models.Index(fields=["device"], condition=Q(ended_at=None), name="open_device_sessions"),
        )


class Portal(models.Model):
    customer = models.OneToOneField(Customer, primary_key=True, on_delete=models.CASCADE)
    link = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    password = models.CharField(max_length=128, blank=True, editable=False)
    version = models.UUIDField(default=uuid.uuid4, editable=False)
    failures = models.PositiveSmallIntegerField(default=0)
    window = models.DateTimeField(null=True)


@receiver(post_save, sender=Customer)
def provision_portal(sender, instance, created, raw, **kwargs):
    if created and not raw:
        Portal.objects.create(customer=instance)


class AccessPoint(Record):
    """One advertised route for a local protocol listener."""

    class Endpoint(models.TextChoices):
        UDP = "openvpn_udp", "OpenVPN · UDP"
        TCP = "openvpn_tcp", "OpenVPN · TCP"
        AWG = "amneziawg", "AmneziaWG · UDP"
        TRUST = "trusttunnel", "TrustTunnel · TCP + UDP"

    endpoint = models.CharField(_("Service"), max_length=20, choices=Endpoint.choices)
    name = models.CharField(_("Connection name"), max_length=64)
    tunnel = models.BooleanField(default=True)
    host = models.CharField(_("Address"), max_length=253, blank=True)
    port = models.PositiveIntegerField(
        _("Port"), null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(65535)]
    )
    enabled = models.BooleanField(_("Enabled"), default=True)
    preferred = models.BooleanField(_("Default"), default=False)
    automatic = models.BooleanField(default=False, editable=False)

    class Meta:
        ordering = ("endpoint", "-preferred", "name")
        constraints = (
            models.UniqueConstraint(
                fields=["endpoint"], condition=Q(preferred=True), name="one_default_route"
            ),
            models.UniqueConstraint(
                fields=["endpoint"], condition=Q(automatic=True), name="one_builtin_route"
            ),
            models.UniqueConstraint(fields=["endpoint", "host", "port"], name="distinct_route_address"),
            models.UniqueConstraint(fields=["endpoint", "name"], name="distinct_route_name"),
            models.CheckConstraint(
                condition=Q(preferred=False) | Q(enabled=True), name="enabled_default_route"
            ),
            models.CheckConstraint(
                condition=Q(automatic=True, tunnel=False, host="", port=None)
                | (Q(automatic=False, port__isnull=False, port__range=(1, 65535)) & ~Q(host="")),
                name="valid_route_address",
            ),
        )

    @property
    def title(self):
        if self.automatic:
            return _("Direct Connection")
        return self.name


class DeviceProfile(Record):
    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="profiles")
    point = models.ForeignKey(AccessPoint, on_delete=models.PROTECT)
    certificate = models.UUIDField(unique=True, editable=False)

    class Meta:
        constraints = (
            models.UniqueConstraint(fields=["device", "point"], name="one_profile_per_point"),
        )


def download_options(transports):
    points = list(AccessPoint.objects.filter(enabled=True, endpoint__startswith="openvpn_"))
    options = {}
    for kind in transports:
        routes = [p for p in points if p.endpoint == "openvpn_" + kind]
        if routes:
            options[kind] = routes
    return options


class Peer(Record):
    device = models.OneToOneField(Device, on_delete=models.CASCADE, related_name="peer")
    slot = models.PositiveIntegerField(unique=True)
    public_key = models.CharField(max_length=44, unique=True)
    private_key = models.TextField(editable=False)
