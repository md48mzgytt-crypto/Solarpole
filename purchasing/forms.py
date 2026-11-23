from django import forms
from django.utils.translation import gettext_lazy as _

from catalogue.models import Item
from core.forms import DateInput
from stock.models import Location

from .models import (PurchaseOrder, PurchaseOrderLine, Receipt, ReceiptLine, Supplier, SupplierInvoice,
                     SupplierPayment)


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
