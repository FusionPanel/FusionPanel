from django.contrib.auth.decorators import user_passes_test
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from accounts.views import is_operator

from .access import address, initial_password
from .forms import CustomerForm, DeviceForm, PlanForm
from .models import Customer, Device, Plan, download_options
from .reports import weekly
from .services import change, save_form


def operator(view):
    return never_cache(user_passes_test(is_operator)(view))


def records(kind, query):
    if kind == "plans":
        return Plan.objects.filter(name__icontains=query)
    return Customer.objects.select_related("plan").filter(
        Q(username__icontains=query) | Q(display_name__icontains=query)
    )


@operator
def listing(request, kind):
    query = request.GET.get("q", "").strip()[:100]
    page = Paginator(records(kind, query), 25).get_page(request.GET.get("page"))
    return render(request, "customers/list.html", {"page": page, "kind": kind, "q": query})


@operator
@transaction.atomic
def edit(request, kind, pk=None):
    form_class = PlanForm if kind == "plans" else CustomerForm
    model = form_class._meta.model
    objects = model.objects
    if request.method == "POST":
        objects = objects.select_for_update()
    record = get_object_or_404(objects, pk=pk) if pk else None
    form = form_class(request.POST if request.method == "POST" else None, instance=record)
    if form.is_valid():
        try:
            saved = save_form(request.user, form)
        except IntegrityError:
            form.add_error(None, _("This name is already in use."))
        else:
            if not pk and kind == "customers":
                return detail(request, saved, secret=initial_password(saved.portal))
            return redirect("customer", pk=saved.pk) if kind == "customers" else redirect("plans")
    return render(request, "customers/edit.html", {"form": form, "kind": kind, "record": record})


def detail(request, customer, form=None, error=None, secret=None):
    return render(
        request,
        "customers/detail.html",
        {
            "transports": download_options(["udp", "tcp"]),
            "customer": customer,
            "portal_url": address(request, customer.portal),
            "initial_password": secret,
            "traffic": weekly(customer),
            "form": form or DeviceForm(),
            "error": error,
        },
    )


@operator
def customer(request, pk):
    return detail(request, get_object_or_404(Customer, pk=pk))


@operator
@require_POST
@transaction.atomic
def update(request, pk, device_id=None):
    record = get_object_or_404(Customer.objects.select_for_update(), pk=pk)
    action = request.POST.get("action")
    if action == "add" and device_id is None:
        form = DeviceForm(request.POST, instance=Device(customer=record))
        if not form.is_valid():
            return detail(request, record, form)
        save_form(request.user, form)
    else:
        target = (
            get_object_or_404(record.devices.select_for_update(), pk=device_id) if device_id else record
        )
        days = request.POST.get("days", "")
        try:
            change(
                request.user, target, action, int(days) if days.isdecimal() and len(days) <= 5 else None
            )
        except ValidationError as exc:
            record.refresh_from_db()
            return detail(request, record, error=exc.messages[0])
    return redirect("customer", pk=pk)
