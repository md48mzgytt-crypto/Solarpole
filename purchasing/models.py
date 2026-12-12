from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from catalogue.models import Item, PoleModel
from stock.models import Location

ZERO = Decimal("0")


class Currency(models.TextChoices):
    XAF = "XAF", "FCFA (XAF)"
    EUR = "EUR", "EUR"
    USD = "USD", "USD"
    CNY = "CNY", "CNY"
    USDT = "USDT", "USDT"


class Supplier(models.Model):
    name = models.CharField(_("name"), max_length=200, unique=True)
    contact_name = models.CharField(_("contact person"), max_length=100, blank=True)
    phone = models.CharField(_("phone"), max_length=50, blank=True)
    email = models.EmailField(_("email"), blank=True)
    country = models.CharField(_("country"), max_length=60, blank=True, default="Cameroun")
    currency = models.CharField(_("currency"), max_length=4, choices=Currency.choices, default=Currency.XAF)
    payment_terms_days = models.PositiveIntegerField(_("payment terms (days)"), default=30)
    lead_time_days = models.PositiveIntegerField(_("lead time (days)"), default=0)
    niu = models.CharField(_("tax ID (NIU)"), max_length=50, blank=True)
    address = models.TextField(_("address"), blank=True)
    is_active = models.BooleanField(_("active"), default=True)

    class Meta:
        verbose_name = _("supplier")
        verbose_name_plural = _("suppliers")
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def balance_due(self):
        invoiced = self.invoices.aggregate(t=Sum("amount"))["t"] or ZERO
        paid = SupplierPayment.objects.filter(invoice__supplier=self).aggregate(t=Sum("amount"))["t"] or ZERO
        return invoiced - paid


class PurchaseOrder(models.Model):
    DRAFT = "draft"
    SENT = "sent"
    PARTIAL = "partial"
    RECEIVED = "received"
    CLOSED = "closed"
    CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (DRAFT, _("Draft")), (SENT, _("Sent")), (PARTIAL, _("Partly received")),
        (RECEIVED, _("Fully received")), (CLOSED, _("Closed")), (CANCELLED, _("Cancelled")),
    ]

    number = models.CharField(_("number"), max_length=30, unique=True)
    supplier = models.ForeignKey(Supplier, verbose_name=_("supplier"), on_delete=models.PROTECT, related_name="orders")
    date = models.DateField(_("order date"), default=timezone.localdate)
    expected_date = models.DateField(_("expected date"), null=True, blank=True)
    currency = models.CharField(_("currency"), max_length=4, choices=Currency.choices, default=Currency.XAF)
    exchange_rate = models.DecimalField(
        _("exchange rate (FCFA per unit)"), max_digits=12, decimal_places=4, default=Decimal("1"),
    )
    status = models.CharField(_("status"), max_length=10, choices=STATUS_CHOICES, default=DRAFT)
    notes = models.TextField(_("notes"), blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("purchase order")
        verbose_name_plural = _("purchase orders")
        ordering = ["-date", "-id"]

    def __str__(self):
        return self.number

    @property
    def total(self):
        return sum((line.amount for line in self.lines.all()), ZERO)

    @property
    def total_xaf(self):
        return self.total * self.exchange_rate

    @property
    def can_receive(self):
        return self.status in (self.SENT, self.PARTIAL)

    @property
    def is_editable(self):
        return self.status == self.DRAFT

    def refresh_status(self):
        if self.status in (self.CANCELLED, self.CLOSED, self.DRAFT):
            return
        lines = list(self.lines.all())
        if lines and all(line.received_qty >= line.quantity for line in lines):
            self.status = self.RECEIVED
        elif any(line.received_qty > 0 for line in lines):
            self.status = self.PARTIAL
        else:
            self.status = self.SENT
        self.save(update_fields=["status"])


class PurchaseOrderLine(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(Item, verbose_name=_("item"), on_delete=models.PROTECT)
    quantity = models.DecimalField(_("quantity"), max_digits=12, decimal_places=3)
    unit_price = models.DecimalField(_("unit price"), max_digits=16, decimal_places=4)

    class Meta:
        verbose_name = _("order line")
        verbose_name_plural = _("order lines")

    @property
    def amount(self):
        return self.quantity * self.unit_price

    @property
    def received_qty(self):
        return (ReceiptLine.objects.filter(po_line=self, receipt__status=Receipt.VALIDATED)
                .aggregate(t=Sum("quantity"))["t"] or ZERO)

    @property
    def remaining_qty(self):
        return max(self.quantity - self.received_qty, ZERO)


class Receipt(models.Model):
    """Goods receipt (bon de réception). Landed costs are spread over the lines at validation."""

    DRAFT = "draft"
    VALIDATED = "validated"
    CANCELLED = "cancelled"
    STATUS_CHOICES = [(DRAFT, _("Draft")), (VALIDATED, _("Validated")), (CANCELLED, _("Cancelled"))]

    number = models.CharField(_("number"), max_length=30, unique=True)
    order = models.ForeignKey(PurchaseOrder, verbose_name=_("purchase order"), on_delete=models.PROTECT, related_name="receipts")
    date = models.DateField(_("receipt date"), default=timezone.localdate)
    location = models.ForeignKey(Location, verbose_name=_("location"), on_delete=models.PROTECT)
    exchange_rate = models.DecimalField(_("exchange rate (FCFA per unit)"), max_digits=12, decimal_places=4, default=Decimal("1"))
    supplier_delivery_ref = models.CharField(_("supplier delivery note"), max_length=50, blank=True)
    freight = models.DecimalField(_("freight (FCFA)"), max_digits=14, decimal_places=0, default=0)
    customs = models.DecimalField(_("customs duties (FCFA)"), max_digits=14, decimal_places=0, default=0)
    transit = models.DecimalField(_("transit / handling (FCFA)"), max_digits=14, decimal_places=0, default=0)
    other_costs = models.DecimalField(_("other costs (FCFA)"), max_digits=14, decimal_places=0, default=0)
    status = models.CharField(_("status"), max_length=10, choices=STATUS_CHOICES, default=DRAFT)
    notes = models.TextField(_("notes"), blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    validated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = _("goods receipt")
        verbose_name_plural = _("goods receipts")
        ordering = ["-date", "-id"]

    def __str__(self):
        return self.number

    @property
    def landed_costs_total(self):
        return self.freight + self.customs + self.transit + self.other_costs

    @property
    def goods_value_xaf(self):
        return sum((line.quantity * line.unit_price for line in self.lines.all()), ZERO) * self.exchange_rate

    @property
    def grand_total_xaf(self):
        return self.goods_value_xaf + self.landed_costs_total

    @property
    def total_value_xaf(self):
        return sum((line.quantity * line.landed_unit_cost for line in self.lines.all()), ZERO)


class ReceiptLine(models.Model):
    receipt = models.ForeignKey(Receipt, on_delete=models.CASCADE, related_name="lines")
    po_line = models.ForeignKey(PurchaseOrderLine, on_delete=models.PROTECT, related_name="receipt_lines")
    item = models.ForeignKey(Item, verbose_name=_("item"), on_delete=models.PROTECT)
    quantity = models.DecimalField(_("quantity received"), max_digits=12, decimal_places=3, default=0)
    unit_price = models.DecimalField(_("unit price (order currency)"), max_digits=16, decimal_places=4)
    lot = models.CharField(_("lot"), max_length=50, blank=True)
    landed_unit_cost = models.DecimalField(_("landed unit cost (FCFA)"), max_digits=16, decimal_places=4, default=0)

    class Meta:
        verbose_name = _("receipt line")
        verbose_name_plural = _("receipt lines")


class SupplierInvoice(models.Model):
    number = models.CharField(_("supplier invoice number"), max_length=50)
    supplier = models.ForeignKey(Supplier, verbose_name=_("supplier"), on_delete=models.PROTECT, related_name="invoices")
    order = models.ForeignKey(PurchaseOrder, verbose_name=_("purchase order"), on_delete=models.SET_NULL, null=True, blank=True, related_name="invoices")
    date = models.DateField(_("invoice date"), default=timezone.localdate)
    due_date = models.DateField(_("due date"), null=True, blank=True)
    amount = models.DecimalField(_("amount (FCFA)"), max_digits=14, decimal_places=0)
    notes = models.CharField(_("notes"), max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        verbose_name = _("supplier invoice")
        verbose_name_plural = _("supplier invoices")
        ordering = ["-date", "-id"]
        unique_together = ("supplier", "number")

    def __str__(self):
        return f"{self.supplier} — {self.number}"

    @property
    def paid(self):
        return self.payments.aggregate(t=Sum("amount"))["t"] or ZERO

    @property
    def balance(self):
        return self.amount - self.paid

    @property
    def is_overdue(self):
        return self.balance > 0 and self.due_date and self.due_date < timezone.localdate()


class SupplierPayment(models.Model):
    METHOD_CHOICES = [
        ("cash", _("Cash")), ("transfer", _("Bank transfer")), ("cheque", _("Cheque")),
        ("mobile", _("Mobile money")),
    ]
    invoice = models.ForeignKey(SupplierInvoice, verbose_name=_("invoice"), on_delete=models.PROTECT, related_name="payments")
    date = models.DateField(_("payment date"), default=timezone.localdate)
    amount = models.DecimalField(_("amount (FCFA)"), max_digits=14, decimal_places=0)
    method = models.CharField(_("method"), max_length=10, choices=METHOD_CHOICES, default="transfer")
    reference = models.CharField(_("reference"), max_length=50, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        verbose_name = _("supplier payment")
        verbose_name_plural = _("supplier payments")
        ordering = ["-date", "-id"]


class PoleImport(models.Model):
    """Finished poles bought abroad (e.g. conical poles from China), received straight into pole stock.

    Each pole received becomes a finished pole with its own serial number, ready to sell, at the
    purchase price converted to FCFA. Freight and customs are not added to the pole cost."""

    DRAFT = "draft"
    RECEIVED = "received"
    CANCELLED = "cancelled"
    STATUS_CHOICES = [(DRAFT, _("Draft")), (RECEIVED, _("Received")), (CANCELLED, _("Cancelled"))]

    number = models.CharField(_("number"), max_length=30, unique=True)
    supplier = models.ForeignKey(Supplier, verbose_name=_("supplier"), on_delete=models.PROTECT,
                                 related_name="pole_imports")
    date = models.DateField(_("order date"), default=timezone.localdate)
    container_ref = models.CharField(_("container or batch"), max_length=100, blank=True)
    currency = models.CharField(_("currency"), max_length=4, choices=Currency.choices, default=Currency.USDT)
    exchange_rate = models.DecimalField(
        _("exchange rate (FCFA per unit)"), max_digits=12, decimal_places=4, default=Decimal("1"),
    )
    location = models.ForeignKey(Location, verbose_name=_("put poles in"), on_delete=models.PROTECT, related_name="+")
    status = models.CharField(_("status"), max_length=10, choices=STATUS_CHOICES, default=DRAFT)
    received_on = models.DateField(_("received on"), null=True, blank=True)
    notes = models.TextField(_("notes"), blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("pole import")
        verbose_name_plural = _("pole imports")
        ordering = ["-date", "-id"]

    def __str__(self):
        return self.number

    @property
    def is_editable(self):
        return self.status == self.DRAFT

    @property
    def total(self):
        return sum((line.amount for line in self.lines.all()), ZERO)

    @property
    def total_xaf(self):
        return self.total * self.exchange_rate

    @property
    def pole_count(self):
        return sum((line.quantity for line in self.lines.all()), 0)


class PoleImportLine(models.Model):
    pole_import = models.ForeignKey(PoleImport, on_delete=models.CASCADE, related_name="lines")
    pole_model = models.ForeignKey(PoleModel, verbose_name=_("pole model"), on_delete=models.PROTECT,
                                   related_name="import_lines")
    quantity = models.PositiveIntegerField(_("number of poles"))
    unit_price = models.DecimalField(_("unit price"), max_digits=16, decimal_places=4, default=0)

    class Meta:
        verbose_name = _("pole import line")
        verbose_name_plural = _("pole import lines")
        ordering = ["id"]

    @property
    def amount(self):
        return self.quantity * self.unit_price

    @property
    def unit_cost_xaf(self):
        """Cost of one pole in FCFA, whole francs."""
        from decimal import ROUND_HALF_UP
        return (self.unit_price * self.pole_import.exchange_rate).quantize(Decimal("1"), ROUND_HALF_UP)
