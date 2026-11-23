from django import forms

from .models import Category, Item


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ["code", "name_fr", "name_en", "sort_order"]


class ItemForm(forms.ModelForm):
    class Meta:
        model = Item
        fields = ["code", "name_fr", "name_en", "category", "unit", "min_stock", "reorder_qty",
                  "default_supplier", "default_location", "is_serialised", "track_lots", "is_active", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 2})}
