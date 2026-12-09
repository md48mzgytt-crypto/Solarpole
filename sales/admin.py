from django.contrib import admin

from .models import Customer, Delivery, SalesOrder


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("name", "city", "phone", "is_active")
    search_fields = ("name",)


@admin.register(SalesOrder)
class SalesOrderAdmin(admin.ModelAdmin):
    list_display = ("number", "customer", "date", "status")
    readonly_fields = ("number", "status")

    def has_delete_permission(self, request, obj=None):
        return False  # records are corrected with cancellations, never deleted


@admin.register(Delivery)
class DeliveryAdmin(admin.ModelAdmin):
    list_display = ("number", "order", "date", "status")
    readonly_fields = ("number", "status")

    def has_delete_permission(self, request, obj=None):
        return False  # records are corrected with cancellations, never deleted
