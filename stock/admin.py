from django.contrib import admin

from .models import InventoryCount, Location, StockMovement


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "kind", "is_active")


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    """Read-only: movements are created by the application, never edited by hand."""
    list_display = ("date", "kind", "item", "location", "quantity", "unit_cost", "reference", "user")
    list_filter = ("kind", "location")
    search_fields = ("item__code", "reference", "lot", "serial_no")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(InventoryCount)
