from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.utils.translation import gettext_lazy as _

from .images import PhotoError, normalise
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
    stamp = forms.ImageField(label=_("Company stamp"), required=False,
                             help_text=_("Photo or scan of the stamp on white paper. Printed at the bottom of every invoice."))
    remove_stamp = forms.BooleanField(label=_("Remove the stamp (to stamp invoices by hand)"), required=False)

    class Meta:
        model = CompanySettings
        fields = ["company_name", "address", "phone", "email", "contact_name", "niu", "rccm",
                  "activity", "city", "invoice_start",
                  "payment_terms", "quote_validity", "payment_method", "transport_mode", "origin_country",
                  "bank_name", "bank_swift", "bank_code", "bank_account", "bank_account_name", "bank_iban",
                  "allow_negative_stock", "operators_see_costs"]
        widgets = {"address": forms.Textarea(attrs={"rows": 3}), "activity": forms.Textarea(attrs={"rows": 3})}

    def clean_logo(self):
        f = self.cleaned_data.get("logo")
        if f and f.size > 500 * 1024:
            raise forms.ValidationError(_("The logo is too large (500 KB maximum)."))
        return f

    def clean_stamp(self):
        f = self.cleaned_data.get("stamp")
        if not f:
            return None
        try:
            return normalise(f.read(), max_side=800, whiten=True)[0]
        except PhotoError:
            raise forms.ValidationError(_("Choose a photo (JPG or PNG, 15 MB maximum)."))

    def save(self, commit=True):
        obj = super().save(commit=False)
        if self.cleaned_data.get("remove_stamp"):
            obj.stamp_data = None
        elif self.cleaned_data.get("stamp"):
            obj.stamp_data = self.cleaned_data["stamp"]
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


class LoginForm(AuthenticationForm):
    """Login form that explains when a username is locked after too many wrong passwords."""

    locked_minutes = 0

    def clean(self):
        from . import lockout
        username = self.cleaned_data.get("username")
        if username and lockout.minutes_left(username):
            self.locked_minutes = lockout.minutes_left(username)
            raise self._locked_error()
        try:
            return super().clean()
        except forms.ValidationError:
            if username and lockout.minutes_left(username):
                self.locked_minutes = lockout.minutes_left(username)
                raise self._locked_error()
            raise

    def _locked_error(self):
        return forms.ValidationError(
            _("Too many wrong passwords. This username is locked for %(minutes)s minutes."),
            code="locked", params={"minutes": self.locked_minutes},
        )
