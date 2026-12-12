from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from catalogue.models import BOMVersion, Item, PoleModel
from stock.models import Location

ZERO = Decimal("0")


class Workstation(models.TextChoices):
    CUTTING = "cutting", _("Cutting")
    WELDING = "welding", _("Welding")
    FINISHING = "finishing", _("Galvanising / painting")
    ASSEMBLY = "assembly", _("Assembly")
    TESTING = "testing", _("Testing")


# BOMVersion field holding the standard hours of each workstation (per pole).
BOM_HOURS_FIELD = {
    Workstation.CUTTING: "hours_cutting", Workstation.WELDING: "hours_welding",
    Workstation.FINISHING: "hours_finishing", Workstation.ASSEMBLY: "hours_assembly",
    Workstation.TESTING: "hours_testing",
}


class CostSettings(models.Model):
    """Labour rates and overhead rule used for standard and actual pole costs (single row)."""

    PERCENT = "percent"
    FIXED = "fixed"
    OVERHEAD_CHOICES = [(PERCENT, _("Percentage of direct cost")), (FIXED, _("Fixed amount per pole"))]

    rate_cutting = models.DecimalField(_("cutting (FCFA/h)"), max_digits=10, decimal_places=0, default=2500)
    rate_welding = models.DecimalField(_("welding (FCFA/h)"), max_digits=10, decimal_places=0, default=3500)
    rate_finishing = models.DecimalField(_("galvanising / painting (FCFA/h)"), max_digits=10, decimal_places=0, default=2500)
    rate_assembly = models.DecimalField(_("assembly (FCFA/h)"), max_digits=10, decimal_places=0, default=3000)
    rate_testing = models.DecimalField(_("testing (FCFA/h)"), max_digits=10, decimal_places=0, default=3000)
    overhead_mode = models.CharField(_("overhead rule"), max_length=10, choices=OVERHEAD_CHOICES, default=PERCENT)
    overhead_value = models.DecimalField(
        _("overhead value"), max_digits=12, decimal_places=2, default=Decimal("10"),
        help_text=_("Percentage (e.g. 10 for 10 %) or amount in FCFA per pole, depending on the rule."),
    )

    class Meta:
        verbose_name = _("cost settings")
        verbose_name_plural = _("cost settings")

    @classmethod
    def get(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj

    def rate(self, workstation):
        return getattr(self, f"rate_{workstation}")

    def overhead(self, direct_cost, poles):
        if self.overhead_mode == self.FIXED:
            return self.overhead_value * poles
        return (direct_cost * self.overhead_value / 100).quantize(Decimal("1"))


class ProductionOrder(models.Model):
    DRAFT = "draft"
    RELEASED = "released"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (DRAFT, _("Draft")), (RELEASED, _("Released")), (IN_PROGRESS, _("In progress")),
        (COMPLETED, _("Completed")), (CANCELLED, _("Cancelled")),
    ]

    number = models.CharField(_("number"), max_length=30, unique=True)
    pole_model = models.ForeignKey(PoleModel, verbose_name=_("pole model"), on_delete=models.PROTECT, related_name="orders")
    bom = models.ForeignKey(BOMVersion, verbose_name=_("BOM version"), on_delete=models.PROTECT, related_name="orders")
    quantity = models.PositiveIntegerField(_("quantity to produce"))
    planned_start = models.DateField(_("planned start"), default=timezone.localdate)
    planned_end = models.DateField(_("planned end"), null=True, blank=True)
    source_location = models.ForeignKey(Location, verbose_name=_("take materials from"), on_delete=models.PROTECT, related_name="+")
    output_location = models.ForeignKey(Location, verbose_name=_("put finished poles in"), on_delete=models.PROTECT, related_name="+")
    status = models.CharField(_("status"), max_length=12, choices=STATUS_CHOICES, default=DRAFT)
    notes = models.TextField(_("notes"), blank=True)
    started_on = models.DateField(_("started on"), null=True, blank=True)
    completed_on = models.DateField(_("completed on"), null=True, blank=True)
    qty_produced = models.PositiveIntegerField(_("poles produced"), default=0)
    qty_scrapped = models.PositiveIntegerField(_("poles scrapped"), default=0)
    # Standard cost per pole frozen at release, actual costs frozen at completion.
    std_unit_cost = models.DecimalField(_("standard cost per pole"), max_digits=14, decimal_places=0, default=0)
    cost_materials = models.DecimalField(_("materials"), max_digits=16, decimal_places=0, default=0)
    cost_paint = models.DecimalField(_("paint"), max_digits=16, decimal_places=0, default=0)
    cost_labour = models.DecimalField(_("labour"), max_digits=16, decimal_places=0, default=0)
    cost_overhead = models.DecimalField(_("overhead"), max_digits=16, decimal_places=0, default=0)
    cost_extras = models.DecimalField(_("extra costs"), max_digits=16, decimal_places=0, default=0)
    unit_cost = models.DecimalField(_("actual cost per pole"), max_digits=14, decimal_places=0, default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("production order")
        verbose_name_plural = _("production orders")
        ordering = ["-planned_start", "-id"]

    def __str__(self):
        return self.number

    @property
    def total_cost(self):
        return self.cost_materials + self.cost_paint + self.cost_labour + self.cost_overhead + self.cost_extras

    @property
    def variance_pct(self):
        if not self.std_unit_cost or not self.unit_cost:
            return None
        return (self.unit_cost - self.std_unit_cost) / self.std_unit_cost * 100

    @property
    def issued_value(self):
        return self.materials.aggregate(t=Sum("issued_value"))["t"] or ZERO


class OrderMaterial(models.Model):
    order = models.ForeignKey(ProductionOrder, on_delete=models.CASCADE, related_name="materials")
    item = models.ForeignKey(Item, verbose_name=_("item"), on_delete=models.PROTECT)
    planned_qty = models.DecimalField(_("planned quantity"), max_digits=14, decimal_places=3, default=0)
    issued_qty = models.DecimalField(_("issued quantity"), max_digits=14, decimal_places=3, default=0)
    issued_value = models.DecimalField(_("issued value"), max_digits=16, decimal_places=2, default=0)

    class Meta:
        ordering = ["item__code"]
        unique_together = ("order", "item")


class OrderLabour(models.Model):
    order = models.ForeignKey(ProductionOrder, on_delete=models.CASCADE, related_name="labour")
    workstation = models.CharField(_("workstation"), max_length=12, choices=Workstation.choices)
    planned_hours = models.DecimalField(_("planned hours"), max_digits=8, decimal_places=2, default=0)
    actual_hours = models.DecimalField(_("actual hours"), max_digits=8, decimal_places=2, null=True, blank=True)
    rate = models.DecimalField(_("rate (FCFA/h)"), max_digits=10, decimal_places=0, default=0)

    class Meta:
        ordering = ["id"]


class OrderPaint(models.Model):
    """Paint of one coat for the whole order: planned from the drawing, actual entered at completion."""

    order = models.ForeignKey(ProductionOrder, on_delete=models.CASCADE, related_name="paints")
    coat = models.PositiveSmallIntegerField(_("coat"))
    color_hex = models.CharField(_("colour"), max_length=7)
    color_label = models.CharField(_("colour name"), max_length=80, blank=True)
    item = models.ForeignKey(Item, verbose_name=_("paint from stock"), on_delete=models.PROTECT, null=True, blank=True)
    planned_litres = models.DecimalField(_("planned litres"), max_digits=10, decimal_places=3, default=0)
    actual_litres = models.DecimalField(_("litres used"), max_digits=10, decimal_places=3, null=True, blank=True)
    unit_cost = models.DecimalField(_("cost per litre"), max_digits=14, decimal_places=4, default=0)

    class Meta:
        ordering = ["coat"]


class OrderExtra(models.Model):
    order = models.ForeignKey(ProductionOrder, on_delete=models.CASCADE, related_name="extras")
    description = models.CharField(_("description"), max_length=200)
    amount = models.DecimalField(_("amount (FCFA)"), max_digits=14, decimal_places=0)

    class Meta:
        ordering = ["id"]


class FinishedPole(models.Model):
    IN_STOCK = "in_stock"
    DELIVERED = "delivered"
    SCRAPPED = "scrapped"
    STATUS_CHOICES = [(IN_STOCK, _("In stock")), (DELIVERED, _("Delivered")), (SCRAPPED, _("Scrapped"))]

    serial_no = models.CharField(_("serial number"), max_length=50, unique=True)
    pole_model = models.ForeignKey(PoleModel, verbose_name=_("pole model"), on_delete=models.PROTECT, related_name="poles")
    order = models.ForeignKey(ProductionOrder, verbose_name=_("production order"), on_delete=models.PROTECT,
                              related_name="poles", null=True, blank=True)
    pole_import = models.ForeignKey("purchasing.PoleImport", verbose_name=_("pole import"), on_delete=models.PROTECT,
                                    related_name="poles", null=True, blank=True)
    produced_on = models.DateField(_("produced on"))
    unit_cost = models.DecimalField(_("cost"), max_digits=14, decimal_places=0)
    location = models.ForeignKey(Location, verbose_name=_("location"), on_delete=models.PROTECT, related_name="+")
    status = models.CharField(_("status"), max_length=10, choices=STATUS_CHOICES, default=IN_STOCK)
    qc_passed = models.BooleanField(_("quality check passed"), default=True)
    note = models.CharField(_("note"), max_length=200, blank=True)

    class Meta:
        verbose_name = _("finished pole")
        verbose_name_plural = _("finished poles")
        ordering = ["-produced_on", "serial_no"]

    def __str__(self):
        return self.serial_no

    @property
    def is_imported(self):
        return self.pole_import_id is not None

    @property
    def paint_litres(self):
        return self.paint_usage.aggregate(t=Sum("litres"))["t"] or ZERO


class PolePaintUsage(models.Model):
    """Paint actually used on one pole, per coat (share of the order's paint)."""

    pole = models.ForeignKey(FinishedPole, on_delete=models.CASCADE, related_name="paint_usage")
    coat = models.PositiveSmallIntegerField(_("coat"))
    color_hex = models.CharField(_("colour"), max_length=7)
    color_label = models.CharField(_("colour name"), max_length=80, blank=True)
    item = models.ForeignKey(Item, verbose_name=_("paint"), on_delete=models.PROTECT, null=True, blank=True)
    litres = models.DecimalField(_("litres"), max_digits=10, decimal_places=3)
    cost = models.DecimalField(_("cost (FCFA)"), max_digits=14, decimal_places=0, default=0)

    class Meta:
        ordering = ["coat"]
