from django import forms
from django.utils.translation import gettext_lazy as _

from catalogue.models import Item, PoleModel
from core.forms import DateInput
from stock.models import Location

from .models import Customer, CustomerPayment, Delivery, SalesOrder, SalesOrderLine


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ["name", "contact_name", "phone", "email", "city", "niu", "address", "is_active", "notes"]
        widgets = {"address": forms.Textarea(attrs={"rows": 2}), "notes": forms.Textarea(attrs={"rows": 2})}


class SalesOrderForm(forms.ModelForm):
    customer = forms.ModelChoiceField(label=_("Customer"), queryset=Customer.objects.filter(is_active=True))

    class Meta:
        model = SalesOrder
        fields = ["customer", "date", "expected_date", "customer_ref", "delivery_address", "notes"]
        widgets = {"date": DateInput(), "expected_date": DateInput(),
                   "delivery_address": forms.Textarea(attrs={"rows": 2}), "notes": forms.Textarea(attrs={"rows": 2})}


class SalesOrderLineForm(forms.ModelForm):
    pole_model = forms.ModelChoiceField(label=_("Pole model"), required=False,
                                        queryset=PoleModel.objects.filter(is_active=True))
    item = forms.ModelChoiceField(label=_("Or item (lamp, panel, kit…)"), required=False,
                                  queryset=Item.objects.filter(is_active=True))

    class Meta:
        model = SalesOrderLine
        fields = ["pole_model", "item", "quantity", "unit_price"]

    def clean(self):
        data = super().clean()
        if self.cleaned_data.get("DELETE"):
            return data
        pole, item = data.get("pole_model"), data.get("item")
        if pole and item:
            raise forms.ValidationError(_("Choose either a pole model or an item on each line, not both."))
        if not pole and not item and (data.get("quantity") or data.get("unit_price")):
            raise forms.ValidationError(_("Choose a pole model or an item."))
        qty = data.get("quantity")
        if qty is not None and qty <= 0:
            self.add_error("quantity", _("Quantity must be greater than zero."))
        if pole and qty is not None and qty != qty.to_integral_value():
            self.add_error("quantity", _("Poles are sold by whole units."))
        price = data.get("unit_price")
        if price is not None and price < 0:
            self.add_error("unit_price", _("The price cannot be negative."))
        return data


SOLineFormSet = forms.inlineformset_factory(
    SalesOrder, SalesOrderLine, form=SalesOrderLineForm, extra=3, can_delete=True, min_num=1, validate_min=True,
)


class DeliverForm(forms.Form):
    location = forms.ModelChoiceField(label=_("Take lamps and items from"),
                                      queryset=Location.objects.filter(is_active=True))

    def __init__(self, *args, order=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["location"].initial = self.best_location(order)

    @staticmethod
    def best_location(order):
        """The location holding the most of the order's lamps and items (else the first raw-materials store)."""
        from django.db.models import Sum

        from stock.models import StockMovement
        items = [line.item_id for line in order.lines.all() if line.item_id] if order else []
        if items:
            best = (StockMovement.objects.filter(item_id__in=items, location__is_active=True)
                    .values("location").annotate(q=Sum("quantity")).order_by("-q").first())
            if best and best["q"] > 0:
                return best["location"]
        main = Location.objects.filter(is_active=True, kind=Location.RAW).first()
        return main.pk if main else None


class DeliveryForm(forms.ModelForm):
    class Meta:
        model = Delivery
        fields = ["date", "location", "received_by", "vehicle", "notes"]
        widgets = {"date": DateInput(), "notes": forms.Textarea(attrs={"rows": 2})}


class CustomerPaymentForm(forms.ModelForm):
    class Meta:
        model = CustomerPayment
        fields = ["date", "amount", "method", "reference"]
        widgets = {"date": DateInput()}

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount <= 0:
            raise forms.ValidationError(_("The amount must be greater than zero."))
        return amount
