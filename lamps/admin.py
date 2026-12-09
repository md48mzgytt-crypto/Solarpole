from django.contrib import admin

from .models import LampSeries, LampVariant


class VariantInline(admin.TabularInline):
    model = LampVariant
    extra = 0


@admin.register(LampSeries)
class LampSeriesAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "brand", "architecture", "is_active")
    inlines = [VariantInline]
