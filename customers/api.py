"""Session-authenticated operator endpoints share the browser's forms and writes."""

from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.forms.models import model_to_dict
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view, parser_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from accounts.views import is_operator

from .access import address, initial_password
from .forms import CustomerForm, DeviceForm, PlanForm
from .models import Customer, Device, Plan
from .services import change, save_form
from .views import records


def serialize(record, detail=False):
    data = {"id": record.pk}
    if isinstance(record, Device):
        return dict(data, name=record.name, enabled=record.enabled)
    for field in ("duration", "quota_gib", "connections", "openvpn", "amneziawg", "trusttunnel"):
        data[field] = getattr(record, field)
    if isinstance(record, Plan):
        return dict(data, name=record.name)
    data.update(
        username=record.username,
        display_name=record.display_name,
        enabled=record.enabled,
        state=record.state,
        plan=record.plan_id,
        expires_at=record.expires_at,
        deadline=record.deadline,
        uploaded=record.uploaded,
        downloaded=record.downloaded,
        first_use=record.first_use,
    )
    if detail:
        data.update(
            email=record.email,
            mobile=record.mobile,
            notes=record.notes,
            devices=[serialize(device) for device in record.devices.all()],
        )
    return data


def operator_api(methods):
    def decorate(func):
        @never_cache
        @api_view(methods)
        @parser_classes([JSONParser])
        def endpoint(request, **kwargs):
            if not is_operator(request.user):
                raise PermissionDenied
            if request.method != "GET" and not isinstance(request.data, dict):
                return Response({"detail": "Expected a JSON object."}, status=400)
            try:
                with transaction.atomic():
                    return func(request, **kwargs)
            except ValidationError as exc:
                return Response({"detail": exc.messages}, status=400)
            except IntegrityError:
                return Response({"detail": "Conflicting record."}, status=409)

        return endpoint

    return decorate


def write(request, form_class, record=None):
    payload = request.data
    if payload.keys() - form_class.base_fields.keys() or any(
        isinstance(v, (dict, list)) for v in payload.values()
    ):
        raise ValidationError("Unexpected fields or values.")
    for key in ("enabled", "openvpn", "amneziawg", "trusttunnel"):
        if key in payload and type(payload[key]) is not bool:
            raise ValidationError("Use true or false for switches.")
    data = model_to_dict(record) if record else {"enabled": True}
    data.update(payload)
    form = form_class(data, instance=record)
    if not form.is_valid():
        return Response({"errors": form.errors.get_json_data()}, status=400)
    saved = save_form(request.user, form)
    result = serialize(saved, True)
    if isinstance(saved, Customer) and request.method == "POST":
        result.update(
            portal_url=address(request, saved.portal),
            initial_master_password=initial_password(saved.portal),
        )
    return Response(result, status=201 if request.method == "POST" else 200)


@operator_api(["GET", "POST"])
def collection(request, kind):
    if request.method == "POST":
        return write(request, PlanForm if kind == "plans" else CustomerForm)
    query = request.GET.get("q", "").strip()[:100]
    page = Paginator(records(kind, query), 25).get_page(request.GET.get("page"))
    return Response(
        {"count": page.paginator.count, "page": page.number, "results": [serialize(r) for r in page]}
    )


@operator_api(["GET", "PATCH"])
def item(request, kind, pk):
    model = Plan if kind == "plans" else Customer
    if request.method == "GET":
        return Response(serialize(get_object_or_404(model, pk=pk), True))
    return write(
        request,
        PlanForm if kind == "plans" else CustomerForm,
        get_object_or_404(model.objects.select_for_update(), pk=pk),
    )


@operator_api(["POST"])
def action(request, pk, device_id=None):
    customer = get_object_or_404(Customer.objects.select_for_update(), pk=pk)
    record = (
        get_object_or_404(customer.devices.select_for_update(), pk=device_id) if device_id else customer
    )
    if request.data.keys() - {"action", "days"}:
        raise ValidationError("Unexpected fields.")
    change(request.user, record, request.data.get("action"), request.data.get("days"))
    return Response(serialize(record, True))


@operator_api(["POST"])
def add_device(request, pk):
    customer = get_object_or_404(Customer.objects.select_for_update(), pk=pk)
    return write(request, DeviceForm, Device(customer=customer))
