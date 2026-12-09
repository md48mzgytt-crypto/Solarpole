from django import forms
from django.utils.translation import gettext_lazy as _

from catalogue.models import Item, PoleModel

from .models import LampSeries, LampVariant


class LampSeriesForm(forms.ModelForm):
    pole_models = forms.ModelMultipleChoiceField(label=_("Recommended pole models"), required=False,
                                                 queryset=PoleModel.objects.filter(is_active=True),
                                                 widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = LampSeries
        fields = ["code", "name", "brand", "architecture", "is_active", "sort_order", "summary_fr", "summary_en",
                  "features_fr", "features_en", "applications_fr", "applications_en", "common_specs_fr",
                  "common_specs_en", "source_url", "pole_models", "notes"]
        widgets = {f: forms.Textarea(attrs={"rows": 4}) for f in
                   ["summary_fr", "summary_en", "features_fr", "features_en", "applications_fr", "applications_en",
                    "common_specs_fr", "common_specs_en"]}
        widgets["notes"] = forms.Textarea(attrs={"rows": 2})


class LampVariantForm(forms.ModelForm):
    item = forms.ModelChoiceField(label=_("Stock item"), required=False, queryset=Item.objects.filter(is_active=True))

    class Meta:
        model = LampVariant
        fields = ["model_code", "led_power_w", "lumens", "panel", "battery_wh", "mounting_height", "pole_top_mm",
                  "autonomy", "item", "sort_order"]


VariantFormSet = forms.inlineformset_factory(LampSeries, LampVariant, form=LampVariantForm, extra=1, can_delete=False)


class PhotoUploadForm(forms.Form):
    caption = forms.CharField(label=_("Caption"), required=False, max_length=200)
