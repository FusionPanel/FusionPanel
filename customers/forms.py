from typing import ClassVar

from django import forms
from django.utils.translation import gettext_lazy as _

from .models import PROTOCOLS, Customer, Device, Plan

LIMITS = ["duration", "quota_gib", "connections", *PROTOCOLS]


class PolicyForm(forms.ModelForm):
    def clean(self):
        data = super().clean()
        plan = data.get("apply_plan")
        if plan:
            self.instance.plan = plan
            data.update({key: getattr(plan, key) for key in LIMITS})
            data["expires_at"] = None
        elif not any(data.get(key) for key in PROTOCOLS):
            raise forms.ValidationError(_("Select at least one protocol."))
        if data.get("duration") and data.get("expires_at"):
            raise forms.ValidationError(_("Choose a date or a number of days, not both."))
        return data


class PlanForm(PolicyForm):
    class Meta:
        model = Plan
        fields = ("name", *LIMITS)


class CustomerForm(PolicyForm):
    apply_plan = forms.ModelChoiceField(
        queryset=Plan.objects.all(),
        required=False,
        label=_("Apply a plan"),
        empty_label=_("Use the settings below"),
        help_text=_("A plan replaces the limits, expiration and protocols below. Usage stays the same."),
    )

    class Meta:
        model = Customer
        fields = (
            "username",
            "display_name",
            "apply_plan",
            "expires_at",
            *LIMITS,
            "email",
            "mobile",
            "notes",
            "enabled",
        )
        widgets: ClassVar = {
            "expires_at": forms.DateTimeInput(
                format="%Y-%m-%dT%H:%M:%S", attrs={"type": "datetime-local", "step": 1}
            ),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }
        help_texts: ClassVar = {"duration": _("Leave both expiration fields blank for no expiration.")}

    def clean_username(self):
        return self.cleaned_data["username"].lower()


class DeviceForm(forms.ModelForm):
    class Meta:
        model = Device
        fields = ("name",)

    def clean_name(self):
        name = self.cleaned_data["name"]
        if self.instance.customer.devices.filter(name=name).exists():
            raise forms.ValidationError(_("This device name is already in use."))
        return name
