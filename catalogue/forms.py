from django import forms
from django.utils.translation import gettext_lazy as _

from .models import Category, Item, PoleModel


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ["code", "name_fr", "name_en", "sort_order"]


class ItemForm(forms.ModelForm):
    class Meta:
        model = Item
        fields = ["code", "name_fr", "name_en", "category", "unit", "min_stock", "reorder_qty",
                  "default_supplier", "default_location", "is_serialised", "track_lots", "is_active", "notes",
                  "tube_length_mm", "tube_diameter_mm", "tube_top_diameter_mm", "tube_thickness_mm"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 2})}


class PoleModelForm(forms.ModelForm):
    design_json = forms.CharField(widget=forms.HiddenInput, required=False)

    class Meta:
        model = PoleModel
        fields = ["code", "name_fr", "name_en", "construction", "led_w", "panel_wp", "battery_wh",
                  "autonomy_nights", "bracket_count", "bracket_length_mm", "base_plate_mm", "target_margin",
                  "is_active", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 2})}

    def clean_bracket_count(self):
        v = self.cleaned_data["bracket_count"]
        if v > 2:
            raise forms.ValidationError(_("0, 1 or 2 brackets."))
        return v
