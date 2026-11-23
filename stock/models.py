from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from catalogue.models import Item


class Location(models.Model):
    RAW = "raw"
    FINISHED = "finished"
    SCRAP = "scrap"
    KIND_CHOICES = [(RAW, _("Raw materials")), (FINISHED, _("Finished goods")), (SCRAP, _("Scrap"))]

    code = models.CharField(_("code"), max_length=20, unique=True)
    name = models.CharField(_("name"), max_length=100)
    kind = models.CharField(_("type"), max_length=10, choices=KIND_CHOICES, default=RAW)
    is_active = models.BooleanField(_("active"), default=True)

    class Meta:
        verbose_name = _("location")
        verbose_name_plural = _("locations")
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} — {self.name}"


class MovementKind(models.TextChoices):
    RECEIPT = "receipt", _("Purchase receipt")
    SUPPLIER_RETURN = "supplier_return", _("Return to supplier")
    PROD_ISSUE = "prod_issue", _("Production issue")
    PROD_OUTPUT = "prod_output", _("Production output")
    PROD_RETURN = "prod_return", _("Return from production")
    DELIVERY = "delivery", _("Customer delivery")
    CUSTOMER_RETURN = "customer_return", _("Customer return")
    SCRAP = "scrap", _("Scrap / loss")
    ADJUSTMENT = "adjustment", _("Inventory adjustment")
    TRANSFER_OUT = "transfer_out", _("Transfer out")
    TRANSFER_IN = "transfer_in", _("Transfer in")
    OPENING = "opening", _("Opening stock")


class StockMovement(models.Model):
    """
    Every change of quantity is one movement. Stock = sum of movements.
    Quantity is signed: positive = in, negative = out.
    Movements are never edited or deleted; a mistake is corrected by a reversing movement.
    """

    date = models.DateField(_("date"), default=timezone.localdate)
    kind = models.CharField(_("type"), max_length=20, choices=MovementKind.choices)
    item = models.ForeignKey(Item, verbose_name=_("item"), on_delete=models.PROTECT, related_name="movements")
    location = models.ForeignKey(Location, verbose_name=_("location"), on_delete=models.PROTECT, related_name="movements")
    quantity = models.DecimalField(_("quantity"), max_digits=14, decimal_places=3)
    unit_cost = models.DecimalField(_("unit cost"), max_digits=16, decimal_places=4, default=0)
    avg_cost_after = models.DecimalField(_("CMUP after"), max_digits=16, decimal_places=4, default=0)
    reference = models.CharField(_("reference"), max_length=50, blank=True)
    lot = models.CharField(_("lot"), max_length=50, blank=True)
    serial_no = models.CharField(_("serial number"), max_length=50, blank=True)
    note = models.CharField(_("note"), max_length=255, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name=_("user"), on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(_("recorded at"), auto_now_add=True)

    class Meta:
        verbose_name = _("stock movement")
        verbose_name_plural = _("stock movements")
        ordering = ["-date", "-id"]
        indexes = [models.Index(fields=["item", "location"]), models.Index(fields=["date"])]

    def __str__(self):
        return f"{self.date} {self.get_kind_display()} {self.item.code} {self.quantity}"

    @property
    def value(self):
        return self.quantity * self.unit_cost


class InventoryCount(models.Model):
    DRAFT = "draft"
    VALIDATED = "validated"
    STATUS_CHOICES = [(DRAFT, _("Draft")), (VALIDATED, _("Validated"))]

    number = models.CharField(_("number"), max_length=30, unique=True)
    date = models.DateField(_("count date"), default=timezone.localdate)
    location = models.ForeignKey(Location, verbose_name=_("location"), on_delete=models.PROTECT)
    status = models.CharField(_("status"), max_length=10, choices=STATUS_CHOICES, default=DRAFT)
    note = models.CharField(_("note"), max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        verbose_name = _("inventory count")
        verbose_name_plural = _("inventory counts")
        ordering = ["-date", "-id"]

    def __str__(self):
        return self.number


class InventoryLine(models.Model):
    count = models.ForeignKey(InventoryCount, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(Item, verbose_name=_("item"), on_delete=models.PROTECT)
    expected_qty = models.DecimalField(_("system quantity"), max_digits=14, decimal_places=3, default=0)
    counted_qty = models.DecimalField(_("counted quantity"), max_digits=14, decimal_places=3, null=True, blank=True)
    reason = models.CharField(_("reason for difference"), max_length=255, blank=True)

    class Meta:
        ordering = ["item__code"]

    @property
    def difference(self):
        if self.counted_qty is None:
            return None
        return self.counted_qty - self.expected_qty

    @property
    def difference_value(self):
        diff = self.difference
        return None if diff is None else diff * self.item.avg_cost


ZERO = Decimal("0")
