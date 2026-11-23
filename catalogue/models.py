from decimal import Decimal

from django.db import models
from django.utils.translation import gettext_lazy as _

from core.models import BilingualNameMixin


class Unit(models.TextChoices):
    PIECE = "pc", _("piece")
    METRE = "m", _("metre")
    KG = "kg", _("kilogram")
    LITRE = "L", _("litre")
    SET = "set", _("set")


class Category(BilingualNameMixin):
    code = models.CharField(_("code"), max_length=20, unique=True)
    sort_order = models.PositiveIntegerField(_("order"), default=0)

    class Meta:
        verbose_name = _("category")
        verbose_name_plural = _("categories")
        ordering = ["sort_order", "code"]


class Item(BilingualNameMixin):
    """A raw material, component or consumable held in stock."""

    code = models.CharField(_("code"), max_length=30, unique=True)
    category = models.ForeignKey(Category, verbose_name=_("category"), on_delete=models.PROTECT, related_name="items")
    unit = models.CharField(_("unit"), max_length=5, choices=Unit.choices, default=Unit.PIECE)
    min_stock = models.DecimalField(_("minimum stock"), max_digits=12, decimal_places=3, default=0)
    reorder_qty = models.DecimalField(_("reorder quantity"), max_digits=12, decimal_places=3, default=0)
    avg_cost = models.DecimalField(
        _("weighted average cost (CMUP)"), max_digits=16, decimal_places=4, default=0,
        help_text=_("Updated automatically at each receipt."),
    )
    default_supplier = models.ForeignKey(
        "purchasing.Supplier", verbose_name=_("default supplier"), on_delete=models.SET_NULL,
        null=True, blank=True, related_name="+",
    )
    default_location = models.ForeignKey(
        "stock.Location", verbose_name=_("default location"), on_delete=models.SET_NULL,
        null=True, blank=True, related_name="+",
    )
    is_serialised = models.BooleanField(_("serial numbers tracked"), default=False)
    track_lots = models.BooleanField(_("lots tracked"), default=False)
    is_active = models.BooleanField(_("active"), default=True)
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        verbose_name = _("item")
        verbose_name_plural = _("items")
        ordering = ["code"]

    # --- stock helpers ----------------------------------------------------
    def stock_qty(self, location=None):
        qs = self.movements.all()
        if location is not None:
            qs = qs.filter(location=location)
        return qs.aggregate(t=models.Sum("quantity"))["t"] or Decimal("0")

    @property
    def stock_value(self):
        return self.stock_qty() * self.avg_cost

    @property
    def below_min(self):
        return self.min_stock > 0 and self.stock_qty() < self.min_stock


class PoleModel(BilingualNameMixin):
    """A finished product: a solar street-light pole model."""

    code = models.CharField(_("code"), max_length=30, unique=True)
    height_m = models.DecimalField(_("height (m)"), max_digits=5, decimal_places=2, null=True, blank=True)
    led_w = models.PositiveIntegerField(_("LED power (W)"), null=True, blank=True)
    panel_wp = models.PositiveIntegerField(_("panel power (Wp)"), null=True, blank=True)
    battery_wh = models.PositiveIntegerField(_("battery energy (Wh)"), null=True, blank=True)
    autonomy_nights = models.PositiveSmallIntegerField(_("autonomy (nights)"), null=True, blank=True)
    target_margin = models.DecimalField(
        _("target margin (%)"), max_digits=5, decimal_places=2, default=Decimal("25"),
    )
    is_active = models.BooleanField(_("active"), default=True)
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        verbose_name = _("pole model")
        verbose_name_plural = _("pole models")
        ordering = ["code"]

    @property
    def current_bom(self):
        return self.bom_versions.order_by("-version_no").first()


class BOMVersion(models.Model):
    """Bill of materials of a pole model. A change creates a new version."""

    pole_model = models.ForeignKey(PoleModel, verbose_name=_("pole model"), on_delete=models.CASCADE, related_name="bom_versions")
    version_no = models.PositiveIntegerField(_("version"), default=1)
    valid_from = models.DateField(_("valid from"), null=True, blank=True)
    hours_cutting = models.DecimalField(_("hours: cutting"), max_digits=6, decimal_places=2, default=0)
    hours_welding = models.DecimalField(_("hours: welding"), max_digits=6, decimal_places=2, default=0)
    hours_finishing = models.DecimalField(_("hours: galvanising / painting"), max_digits=6, decimal_places=2, default=0)
    hours_assembly = models.DecimalField(_("hours: assembly"), max_digits=6, decimal_places=2, default=0)
    hours_testing = models.DecimalField(_("hours: testing"), max_digits=6, decimal_places=2, default=0)

    class Meta:
        verbose_name = _("BOM version")
        verbose_name_plural = _("BOM versions")
        unique_together = ("pole_model", "version_no")
        ordering = ["pole_model", "-version_no"]

    def __str__(self):
        return f"{self.pole_model.code} v{self.version_no}"

    @property
    def total_hours(self):
        return (self.hours_cutting + self.hours_welding + self.hours_finishing
                + self.hours_assembly + self.hours_testing)

    @property
    def material_cost(self):
        return sum((line.quantity * line.item.avg_cost for line in self.lines.select_related("item")), Decimal("0"))


class BOMLine(models.Model):
    bom = models.ForeignKey(BOMVersion, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(Item, verbose_name=_("item"), on_delete=models.PROTECT, related_name="bom_lines")
    quantity = models.DecimalField(_("quantity"), max_digits=12, decimal_places=3)

    class Meta:
        verbose_name = _("BOM line")
        verbose_name_plural = _("BOM lines")

    def __str__(self):
        return f"{self.item.code} × {self.quantity}"
