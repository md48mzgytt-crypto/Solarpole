from django import forms
from django.utils.translation import gettext_lazy as _

from catalogue.models import BOMVersion, Item, PoleModel
from core.forms import DateInput
from stock.models import Location

from .models import CostSettings, OrderExtra


class CostSettingsForm(forms.ModelForm):
    class Meta:
        model = CostSettings
        fields = ["rate_cutting", "rate_welding", "rate_finishing", "rate_assembly", "rate_testing",
                  "overhead_mode", "overhead_value"]


class BOMHoursForm(forms.ModelForm):
    class Meta:
        model = BOMVersion
        fields = ["hours_cutting", "hours_welding", "hours_finishing", "hours_assembly", "hours_testing"]


class BOMLineForm(forms.Form):
    item = forms.ModelChoiceField(label=_("Item"), queryset=Item.objects.filter(is_active=True), required=False)
    quantity = forms.DecimalField(label=_("Quantity per pole"), max_digits=12, decimal_places=3, required=False, min_value=0)


BOMLineFormSet = forms.formset_factory(BOMLineForm, extra=3)


class ProductionOrderForm(forms.Form):
    pole_model = forms.ModelChoiceField(label=_("Pole model"), queryset=PoleModel.objects.filter(is_active=True))
    quantity = forms.IntegerField(label=_("Quantity to produce"), min_value=1, max_value=10000)
    planned_start = forms.DateField(label=_("Planned start"), widget=DateInput())
    planned_end = forms.DateField(label=_("Planned end"), widget=DateInput(), required=False)
    source_location = forms.ModelChoiceField(label=_("Take materials from"), queryset=Location.objects.filter(is_active=True))
    output_location = forms.ModelChoiceField(label=_("Put finished poles in"), queryset=Location.objects.filter(is_active=True))
    notes = forms.CharField(label=_("Notes"), required=False, widget=forms.Textarea(attrs={"rows": 2}))


class ExtraIssueForm(forms.Form):
    item = forms.ModelChoiceField(label=_("Item"), queryset=Item.objects.filter(is_active=True))
    quantity = forms.DecimalField(label=_("Quantity"), min_value=0.001, max_digits=12, decimal_places=3)


class ExtraCostForm(forms.ModelForm):
    class Meta:
        model = OrderExtra
        fields = ["description", "amount"]
