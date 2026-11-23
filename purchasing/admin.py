from django.contrib import admin

from .models import PurchaseOrder, Supplier, SupplierInvoice


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ("name", "country", "currency", "phone", "is_active")
    search_fields = ("name",)


@admin.register(PurchaseOrder)
class PurchaseOrderAdmin(admin.ModelAdmin):
    list_display = ("number", "supplier", "date", "status")
    readonly_fields = ("number", "status")


admin.site.register(SupplierInvoice)
