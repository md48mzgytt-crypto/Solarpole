from django import forms
from django.utils.translation import gettext_lazy as _

from catalogue.models import Item, PoleModel
from core.forms import DateInput
from stock.models import Location

from .models import (PoleImport, PoleImportLine, PurchaseOrder, PurchaseOrderLine, Receipt, ReceiptLine, Supplier,
                     SupplierInvoice, SupplierPayment)


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ["name", "contact_name", "phone", "email", "country", "currency", "payment_terms_days",
                  "lead_time_days", "niu", "address", "is_active"]
        widgets = {"address": forms.Textarea(attrs={"rows": 2})}


class PurchaseOrderForm(forms.ModelForm):
    class Meta:
        model = PurchaseOrder
        fields = ["supplier", "date", "expected_date", "currency", "exchange_rate", "notes"]
        widgets = {"date": DateInput(), "expected_date": DateInput(), "notes": forms.Textarea(attrs={"rows": 2})}

    def clean(self):
        data = super().clean()
        if data.get("currency") == "XAF":
            data["exchange_rate"] = 1
        elif not data.get("exchange_rate") or data["exchange_rate"] <= 0:
            self.add_error("exchange_rate", _("Enter the exchange rate for this currency."))
        return data


class PurchaseOrderLineForm(forms.ModelForm):
    item = forms.ModelChoiceField(label=_("Item"), queryset=Item.objects.filter(is_active=True))

    class Meta:
        model = PurchaseOrderLine
        fields = ["item", "quantity", "unit_price"]


POLineFormSet = forms.inlineformset_factory(
    PurchaseOrder, PurchaseOrderLine, form=PurchaseOrderLineForm, extra=3, can_delete=True, min_num=1,
    validate_min=True,
)


class ReceiveForm(forms.Form):
    location = forms.ModelChoiceField(label=_("Receive into location"), queryset=Location.objects.filter(is_active=True))


class ReceiptForm(forms.ModelForm):
    class Meta:
        model = Receipt
        fields = ["date", "location", "exchange_rate", "supplier_delivery_ref", "freight", "customs", "transit",
                  "other_costs", "notes"]
        widgets = {"date": DateInput(), "notes": forms.Textarea(attrs={"rows": 2})}


class ReceiptLineForm(forms.ModelForm):
    class Meta:
        model = ReceiptLine
        fields = ["quantity", "lot"]


ReceiptLineFormSet = forms.inlineformset_factory(
    Receipt, ReceiptLine, form=ReceiptLineForm, extra=0, can_delete=False,
)


class SupplierInvoiceForm(forms.ModelForm):
    class Meta:
        model = SupplierInvoice
        fields = ["supplier", "number", "order", "date", "due_date", "amount", "notes"]
        widgets = {"date": DateInput(), "due_date": DateInput()}


class SupplierPaymentForm(forms.ModelForm):
    class Meta:
        model = SupplierPayment
        fields = ["date", "amount", "method", "reference"]
        widgets = {"date": DateInput()}


# --- Imported poles -----------------------------------------------------------

class PoleImportForm(forms.ModelForm):
    """Prices (currency, exchange rate) are only shown to people allowed to see costs."""

    class Meta:
        model = PoleImport
        fields = ["supplier", "date", "container_ref", "location", "currency", "exchange_rate", "notes"]
        widgets = {"date": DateInput(), "notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, show_costs=True, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["location"].queryset = Location.objects.filter(is_active=True)
        self.fields["supplier"].queryset = Supplier.objects.filter(is_active=True)
        self.fields["container_ref"].help_text = _("Optional, e.g. the container number.")
        if not show_costs:
            del self.fields["currency"]
            del self.fields["exchange_rate"]

    def clean(self):
        data = super().clean()
        if "currency" not in self.fields:
            return data
        if data.get("currency") == "XAF":
            data["exchange_rate"] = 1
        elif not data.get("exchange_rate") or data["exchange_rate"] <= 0:
            self.add_error("exchange_rate", _("Enter the exchange rate for this currency."))
        return data


class PoleImportLineForm(forms.ModelForm):
    """The pole model is typed: suggestions come from the list; a new name creates an imported pole model."""

    pole_model = forms.CharField(
        label=_("Pole model"), required=False, max_length=200,
        widget=forms.TextInput(attrs={"list": "pole-list", "autocomplete": "off"}))

    class Meta:
        model = PoleImportLine
        fields = ["quantity", "unit_price"]  # the typed pole model is handled in clean_pole_model() and save()

    field_order = ["pole_model", "quantity", "unit_price"]

    def __init__(self, *args, show_costs=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not show_costs:
            del self.fields["unit_price"]
        if self.instance.pk and self.instance.pole_model_id:
            from sales.forms import product_label
            self.initial["pole_model"] = product_label(self.instance.pole_model)

    def clean_pole_model(self):
        from sales.forms import find_by_text
        text = " ".join(self.cleaned_data.get("pole_model", "").split())
        if not text:
            return None
        pole = find_by_text(PoleModel, text)
        if pole is None:
            pole = PoleModel(name_fr=text, name_en=text, construction=PoleModel.IMPORTED)
        return pole

    def clean(self):
        data = super().clean()
        if self.cleaned_data.get("DELETE"):
            return data
        pole, qty = data.get("pole_model"), data.get("quantity")
        if not pole and (qty or data.get("unit_price")):
            self.add_error("pole_model", _("Type the pole model."))
        if pole and not qty:
            self.add_error("quantity", _("Enter the number of poles."))
        price = data.get("unit_price")
        if price is not None and price < 0:
            self.add_error("unit_price", _("The price cannot be negative."))
        return data

    def save(self, commit=True):
        from sales.forms import new_pole_code
        pole = self.cleaned_data.get("pole_model")
        if pole is not None and pole.pk is None:
            same = PoleModel.objects.filter(name_fr__iexact=pole.name_fr).first()
            if same:
                pole = same
            else:
                pole.code = new_pole_code(pole.name_fr)
                pole.save()
        self.instance.pole_model = pole
        return super().save(commit)


class BasePoleImportLineFormSet(forms.BaseInlineFormSet):
    def __init__(self, *args, show_costs=True, **kwargs):
        self.show_costs = show_costs
        super().__init__(*args, **kwargs)

    def get_form_kwargs(self, index):
        kwargs = super().get_form_kwargs(index)
        kwargs["show_costs"] = self.show_costs
        return kwargs

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        if not any(f.cleaned_data.get("pole_model") and not f.cleaned_data.get("DELETE") for f in self.forms):
            raise forms.ValidationError(_("Add at least one pole model."))


PoleImportLineFormSet = forms.inlineformset_factory(
    PoleImport, PoleImportLine, form=PoleImportLineForm, formset=BasePoleImportLineFormSet,
    extra=3, can_delete=True,
)
