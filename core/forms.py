from django import forms
from django.utils.translation import gettext_lazy as _

from .models import CompanySettings


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        kwargs.setdefault("format", "%Y-%m-%d")
        super().__init__(**kwargs)


class CompanySettingsForm(forms.ModelForm):
    logo = forms.ImageField(label=_("Logo"), required=False,
                            help_text=_("PNG or JPG, at most 500 KB. Shown on printed documents."))
    remove_logo = forms.BooleanField(label=_("Remove the logo"), required=False)

    class Meta:
        model = CompanySettings
        fields = ["company_name", "address", "phone", "email", "niu", "rccm", "allow_negative_stock",
                  "operators_see_costs"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3})}

    def clean_logo(self):
        f = self.cleaned_data.get("logo")
        if f and f.size > 500 * 1024:
            raise forms.ValidationError(_("The logo is too large (500 KB maximum)."))
        return f

    def save(self, commit=True):
        obj = super().save(commit=False)
        f = self.cleaned_data.get("logo")
        if self.cleaned_data.get("remove_logo"):
            obj.logo_data, obj.logo_type = None, ""
            obj.logo_version += 1
        elif f:
            obj.logo_data = f.read()
            obj.logo_type = getattr(f, "content_type", "") or "image/png"
            obj.logo_version += 1
        if commit:
            obj.save()
        return obj


class DateRangeForm(forms.Form):
    date_from = forms.DateField(label=_("From"), required=False, widget=DateInput())
    date_to = forms.DateField(label=_("To"), required=False, widget=DateInput())
