from django.contrib import admin

from .models import BOMLine, BOMVersion, Category, Item, PoleModel


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("code", "name_fr", "name_en", "sort_order")


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):
    list_display = ("code", "name_fr", "category", "unit", "min_stock", "avg_cost", "is_active")
    list_filter = ("category", "is_active")
    search_fields = ("code", "name_fr", "name_en")
    readonly_fields = ("avg_cost",)


class BOMLineInline(admin.TabularInline):
    model = BOMLine
    extra = 3
    autocomplete_fields = ("item",)


@admin.register(BOMVersion)
class BOMVersionAdmin(admin.ModelAdmin):
    inlines = [BOMLineInline]
    list_display = ("__str__", "valid_from")


class BOMVersionInline(admin.TabularInline):
    model = BOMVersion
    extra = 0
    show_change_link = True
    fields = ("version_no", "valid_from")


@admin.register(PoleModel)
class PoleModelAdmin(admin.ModelAdmin):
    list_display = ("code", "name_fr", "height_m", "led_w", "panel_wp", "battery_wh", "target_margin", "is_active")
    inlines = [BOMVersionInline]
