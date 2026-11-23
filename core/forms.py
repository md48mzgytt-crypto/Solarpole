from django import forms
from django.utils.translation import gettext_lazy as _

from .models import CompanySettings


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        kwargs.setdefault("format", "%Y-%m-%d")
        super().__init__(**kwargs)


class CompanySettingsForm(forms.ModelForm):
    class Meta:
        model = CompanySettings
        fields = ["company_name", "address", "phone", "email", "niu", "rccm", "logo", "allow_negative_stock"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3})}


class DateRangeForm(forms.Form):
    date_from = forms.DateField(label=_("From"), required=False, widget=DateInput())
    date_to = forms.DateField(label=_("To"), required=False, widget=DateInput())
