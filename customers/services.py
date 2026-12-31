import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from .models import PROTOCOLS, Audit, Counter, Customer, Device, Session, Usage


def log(actor, record, action):
    Audit.objects.create(actor=actor, kind=record._meta.model_name, target=record.pk, action=action)


@transaction.atomic
def save_form(actor, form):
    action = "create" if form.instance._state.adding else "edit"
    record = form.save()
    log(actor, record, action)
    return record


@transaction.atomic
def change(actor, record, action, days=None):
    if action in ("enable", "disable") and isinstance(record, (Customer, Device)):
        record.enabled = action == "enable"
    elif action == "reset" and isinstance(record, Customer):
        record.uploaded = record.downloaded = 0
        record.usage_period = uuid.uuid4()
    elif action == "extend" and isinstance(record, Customer):
        if type(days) is not int or not 1 <= days <= 36500:
            raise ValidationError(_("Enter a number of days from 1 to 36500."))
        if record.duration and not record.first_use:
            record.duration += days
        elif record.deadline:
            record.expires_at = max(record.deadline, timezone.now()) + timedelta(days=days)
            record.duration = None
        else:
            raise ValidationError(_("This account has no expiration."))
    else:
        raise ValidationError(_("Unknown action."))
    record.full_clean()
    record.save()
    log(actor, record, action)


@transaction.atomic
def start_session(device_id, protocol, session_id, listener="", reserve=False):
    """Called only after successful authentication, never from a browser."""
    if protocol not in PROTOCOLS or not isinstance(session_id, uuid.UUID):
        return False
    device = Device.objects.get(pk=device_id)
    customer = Customer.objects.select_for_update().get(pk=device.customer_id)
    device.refresh_from_db()
    now = timezone.now()
    if (
        not device.enabled
        or not getattr(customer, protocol)
        or customer.state_at(now) not in ("waiting", "enabled")
    ):
        return False
    existing = Session.objects.filter(pk=session_id).first()
    if existing:
        return (
            existing.device_id == device.pk
            and existing.protocol == protocol
            and existing.ended_at is None
        )
    if (
        customer.connections
        and Session.objects.filter(device__customer=customer, ended_at=None).count()
        >= customer.connections
    ):
        return False
    Session.objects.create(listener=listener, pk=session_id, device=device, protocol=protocol)
    if not reserve and not customer.first_use:
        customer.first_use = now
        customer.save(update_fields=["first_use"])
    return True


def end_session(session_id):
    return Session.objects.filter(pk=session_id, ended_at=None).update(ended_at=timezone.now())


@transaction.atomic
def account(device_id, protocol, generation, uploaded, downloaded):
    """Consume an absolute sample exactly once, even after quota exhaustion."""
    if protocol not in PROTOCOLS or not isinstance(generation, uuid.UUID):
        raise ValueError("Invalid counter identity")
    if any(type(n) is not int or not 0 <= n < 2**63 for n in (uploaded, downloaded)):
        raise ValueError("Invalid counter value")
    device = Device.objects.get(pk=device_id)
    customer = Customer.objects.select_for_update().get(pk=device.customer_id)
    counter, _ = Counter.objects.get_or_create(device=device, protocol=protocol, generation=generation)
    up = uploaded - counter.uploaded
    down = downloaded - counter.downloaded
    if up < 0 or down < 0:
        raise ValueError("Counter decreased. Check sample ordering and generation.")
    if up or down:
        Usage.objects.create(counter=counter, period=customer.usage_period, uploaded=up, downloaded=down)
        counter.uploaded, counter.downloaded = uploaded, downloaded
        counter.save(update_fields=["uploaded", "downloaded"])
        customer.uploaded += up
        customer.downloaded += down
        customer.save(update_fields=["uploaded", "downloaded"])
    return customer.state
