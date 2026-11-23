from django import forms
from django.utils.translation import gettext_lazy as _

from catalogue.models import Item
from core.forms import DateInput

from .models import InventoryCount, InventoryLine, Location


class LocationForm(forms.ModelForm):
    class Meta:
        model = Location
        fields = ["code", "name", "kind", "is_active"]


class MovementForm(forms.Form):
    OPENING = "opening"
    ADJ_IN = "adj_in"
    ADJ_OUT = "adj_out"
    SCRAP = "scrap"
    TRANSFER = "transfer"
    ACTIONS = [
        (OPENING, _("Opening stock (with unit cost)")),
        (ADJ_IN, _("Adjustment: add quantity")),
        (ADJ_OUT, _("Adjustment: remove quantity")),
        (SCRAP, _("Scrap / loss")),
        (TRANSFER, _("Transfer between locations")),
    ]

    action = forms.ChoiceField(label=_("Movement"), choices=ACTIONS)
    date = forms.DateField(label=_("Date"), widget=DateInput())
    item = forms.ModelChoiceField(label=_("Item"), queryset=Item.objects.filter(is_active=True))
    location = forms.ModelChoiceField(label=_("Location"), queryset=Location.objects.filter(is_active=True))
    to_location = forms.ModelChoiceField(label=_("Destination (transfer)"), required=False,
                                         queryset=Location.objects.filter(is_active=True))
    quantity = forms.DecimalField(label=_("Quantity"), min_value=0.001, max_digits=14, decimal_places=3)
    unit_cost = forms.DecimalField(label=_("Unit cost FCFA (opening stock)"), required=False, min_value=0,
                                   max_digits=16, decimal_places=4)
    lot = forms.CharField(label=_("Lot"), required=False, max_length=50)
    note = forms.CharField(label=_("Reason / note"), required=False, max_length=255)

    def clean(self):
        data = super().clean()
        action = data.get("action")
        if action == self.TRANSFER and not data.get("to_location"):
            self.add_error("to_location", _("Choose the destination location."))
        if action == self.OPENING and data.get("unit_cost") is None:
            self.add_error("unit_cost", _("Opening stock needs a unit cost."))
        if action in (self.ADJ_IN, self.ADJ_OUT, self.SCRAP) and not data.get("note"):
            self.add_error("note", _("Give a reason for this movement."))
        return data


class InventoryCountForm(forms.ModelForm):
    class Meta:
        model = InventoryCount
        fields = ["date", "location", "note"]
        widgets = {"date": DateInput()}


class InventoryLineForm(forms.ModelForm):
    class Meta:
        model = InventoryLine
        fields = ["counted_qty", "reason"]


InventoryLineFormSet = forms.inlineformset_factory(
    InventoryCount, InventoryLine, form=InventoryLineForm, extra=0, can_delete=False,
)
