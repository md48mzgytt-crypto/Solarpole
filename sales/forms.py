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
    """The customer is typed by name: an existing customer is picked if the name matches, otherwise a new
    customer is created when the order is saved."""

    customer_name = forms.CharField(
        label=_("Customer name"), max_length=200,
        help_text=_("Start typing: existing customers are suggested. A new name creates a new customer."),
        widget=forms.TextInput(attrs={"list": "customer-list", "autocomplete": "off", "autocapitalize": "words"}),
    )
    customer_phone = forms.CharField(label=_("Customer phone"), max_length=50, required=False)

    class Meta:
        model = SalesOrder
        fields = ["date", "expected_date", "customer_ref", "delivery_address", "notes"]
        widgets = {"date": DateInput(), "expected_date": DateInput(),
                   "delivery_address": forms.Textarea(attrs={"rows": 2}), "notes": forms.Textarea(attrs={"rows": 2})}

    field_order = ["customer_name", "customer_phone", "date", "expected_date", "customer_ref",
                   "delivery_address", "notes"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        customer = self.instance.customer if self.instance.customer_id else self.initial.get("customer")
        if customer:
            self.fields["customer_name"].initial = customer.name
            self.fields["customer_phone"].initial = customer.phone
            if not self.instance.pk and not self.initial.get("delivery_address"):
                self.fields["delivery_address"].initial = customer.address

    def clean_customer_name(self):
        name = " ".join(self.cleaned_data["customer_name"].split())
        if not name:
            raise forms.ValidationError(_("Enter the customer's name."))
        return name

    @staticmethod
    def find_customer(name):
        return Customer.objects.filter(name__iexact=name).first()

    def save(self, commit=True):
        order = super().save(commit=False)
        name = self.cleaned_data["customer_name"]
        phone = self.cleaned_data.get("customer_phone", "").strip()
        address = self.cleaned_data.get("delivery_address", "").strip()
        customer = self.find_customer(name)
        if customer is None:
            customer = Customer.objects.create(name=name, phone=phone, address=address)
            self.customer_created = True
        else:
            # Fill in details the customer record does not have yet; never overwrite what is there.
            changed = []
            if phone and not customer.phone:
                customer.phone = phone
                changed.append("phone")
            if address and not customer.address:
                customer.address = address
                changed.append("address")
            if not customer.is_active:
                customer.is_active = True
                changed.append("is_active")
            if changed:
                customer.save(update_fields=changed)
            self.customer_created = False
        order.customer = customer
        if commit:
            order.save()
        return order


def product_label(obj):
    return f"{obj.code} — {obj.name}"


def find_by_text(model, text):
    """Finds a pole model or item from what was typed: 'CODE — name' (a suggestion), the code or the name."""
    code = text.split(" — ", 1)[0].strip()
    return (model.objects.filter(code__iexact=code).first()
            or model.objects.filter(name_fr__iexact=text).first()
            or model.objects.filter(name_en__iexact=text).first())


def new_pole_code(name):
    base = "-".join("".join(ch if ch.isalnum() else " " for ch in name.upper()).split())[:26] or "POTEAU"
    code, n = base, 2
    while PoleModel.objects.filter(code=code).exists():
        code, n = f"{base}-{n}", n + 1
    return code


class SalesOrderLineForm(forms.ModelForm):
    """Pole model and item are typed: suggestions come from the lists; a new pole model name creates the model."""

    pole_model = forms.CharField(
        label=_("Pole model"), required=False, max_length=200,
        widget=forms.TextInput(attrs={"list": "pole-list", "autocomplete": "off"}))
    item = forms.CharField(
        label=_("Or item (lamp, panel, kit…)"), required=False, max_length=200,
        widget=forms.TextInput(attrs={"list": "item-list", "autocomplete": "off"}))

    class Meta:
        model = SalesOrderLine
        fields = ["pole_model", "item", "service", "quantity", "unit_price"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            if self.instance.pole_model_id:
                self.initial["pole_model"] = product_label(self.instance.pole_model)
            if self.instance.item_id:
                self.initial["item"] = product_label(self.instance.item)

    def clean_pole_model(self):
        text = " ".join(self.cleaned_data.get("pole_model", "").split())
        if not text:
            return None
        pole = find_by_text(PoleModel, text)
        if pole is None:
            # A new pole model, saved with the order; its drawing and costs can be completed later.
            pole = PoleModel(name_fr=text, name_en=text)
            self.new_pole = True
        return pole

    def clean_item(self):
        text = " ".join(self.cleaned_data.get("item", "").split())
        if not text:
            return None
        item = find_by_text(Item, text)
        if item is None:
            msg = _("No item called “%(t)s”. Choose one of the suggestions, or add the item to the catalogue first.")
            raise forms.ValidationError(msg % {"t": text})
        return item

    def clean(self):
        data = super().clean()
        if self.cleaned_data.get("DELETE"):
            return data
        pole, item = data.get("pole_model"), data.get("item")
        service = data["service"] = " ".join((data.get("service") or "").split())
        if sum(bool(x) for x in (pole, item, service)) > 1:
            raise forms.ValidationError(_("Fill in only one box on each line: a pole model, an item or a service."))
        if not pole and not item and not service and not self.errors.get("item") and (data.get("quantity") or data.get("unit_price")):
            raise forms.ValidationError(_("Enter a pole model, an item or a service."))
        qty = data.get("quantity")
        if qty is not None and qty <= 0:
            self.add_error("quantity", _("Quantity must be greater than zero."))
        if pole and qty is not None and qty != qty.to_integral_value():
            self.add_error("quantity", _("Poles are sold by whole units."))
        price = data.get("unit_price")
        if price is not None and price < 0:
            self.add_error("unit_price", _("The price cannot be negative."))
        return data

    def save(self, commit=True):
        pole = self.cleaned_data.get("pole_model")
        if pole is not None and pole.pk is None:
            # Two lines of the same order may type the same new name: create it only once.
            same = PoleModel.objects.filter(name_fr__iexact=pole.name_fr).first()
            if same:
                pole = same
            else:
                pole.code = new_pole_code(pole.name_fr)
                pole.save()
            self.instance.pole_model = pole
        return super().save(commit)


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
