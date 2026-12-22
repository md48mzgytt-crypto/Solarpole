"""
Sales and distribution: customers, sales orders, delivery notes and customer payments.

A sales order line sells either a pole model (delivered as finished poles, chosen by serial number)
or a stocked item such as a lamp, a panel or a kit (delivered by quantity, taken out of stock at CMUP).
Nothing is ever deleted: a draft delivery is cancelled, a confirmed order is cancelled or closed.
"""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from catalogue.models import Item, PoleModel
from production.models import FinishedPole
from stock.models import Location

ZERO = Decimal("0")


class Customer(models.Model):
    name = models.CharField(_("name"), max_length=200, unique=True)
    contact_name = models.CharField(_("contact person"), max_length=100, blank=True)
    phone = models.CharField(_("phone"), max_length=50, blank=True)
    email = models.EmailField(_("email"), blank=True)
    city = models.CharField(_("city"), max_length=100, blank=True)
    niu = models.CharField(_("tax ID (NIU)"), max_length=50, blank=True)
    address = models.TextField(_("address"), blank=True)
    is_active = models.BooleanField(_("active"), default=True)
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        verbose_name = _("customer")
        verbose_name_plural = _("customers")
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def balance_due(self):
        """Value delivered not yet paid (negative = deposit received in advance)."""
        orders = self.orders.exclude(status=SalesOrder.CANCELLED)
        return sum((o.delivered_value for o in orders), ZERO) - sum((o.paid for o in orders), ZERO)


class SalesOrder(models.Model):
    DRAFT = "draft"
    CONFIRMED = "confirmed"
    PARTIAL = "partial"
    DELIVERED = "delivered"
    CLOSED = "closed"
    CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (DRAFT, _("Draft")), (CONFIRMED, _("Confirmed")), (PARTIAL, _("Partly delivered")),
        (DELIVERED, _("Fully delivered")), (CLOSED, _("Closed")), (CANCELLED, _("Cancelled")),
    ]

    number = models.CharField(_("number"), max_length=30, unique=True)
    customer = models.ForeignKey(Customer, verbose_name=_("customer"), on_delete=models.PROTECT, related_name="orders")
    date = models.DateField(_("order date"), default=timezone.localdate)
    expected_date = models.DateField(_("delivery date planned"), null=True, blank=True)
    customer_ref = models.CharField(_("customer reference"), max_length=50, blank=True)
    delivery_address = models.TextField(_("delivery address / site"), blank=True)
    status = models.CharField(_("status"), max_length=10, choices=STATUS_CHOICES, default=DRAFT)
    notes = models.TextField(_("notes"), blank=True)
    # Given once, when the invoice is created; never changed afterwards.
    invoice_number = models.CharField(_("invoice number"), max_length=30, blank=True, editable=False)
    invoice_date = models.DateField(_("invoice date"), null=True, blank=True, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("sales order")
        verbose_name_plural = _("sales orders")
        ordering = ["-date", "-id"]

    def __str__(self):
        return self.number

    @property
    def total(self):
        return sum((line.amount for line in self.lines.all()), ZERO)

    @property
    def paid(self):
        return self.payments.aggregate(t=Sum("amount"))["t"] or ZERO

    @property
    def balance(self):
        """Amount of the order still to be paid."""
        return self.total - self.paid

    @property
    def delivered_value(self):
        return sum((line.delivered_qty * line.unit_price for line in self.lines.all()), ZERO)

    @property
    def delivered_cost(self):
        return (DeliveryLine.objects.filter(so_line__order=self, delivery__status=Delivery.VALIDATED)
                .aggregate(t=Sum("total_cost"))["t"] or ZERO)

    @property
    def margin(self):
        return self.delivered_value - self.delivered_cost

    @property
    def is_editable(self):
        return self.status == self.DRAFT

    @property
    def can_deliver(self):
        return self.status in (self.CONFIRMED, self.PARTIAL)

    @property
    def can_cancel(self):
        """Nothing has left the stock yet. (An order of services only is 'delivered' as soon as it is confirmed.)"""
        return (self.status in (self.DRAFT, self.CONFIRMED)
                or (self.status == self.DELIVERED
                    and not self.deliveries.filter(status=Delivery.VALIDATED).exists()))

    @property
    def can_invoice(self):
        return not self.invoice_number and self.status in (self.CONFIRMED, self.PARTIAL, self.DELIVERED)

    def refresh_status(self):
        """Services (installation, transport…) are not delivered from stock: only the goods count."""
        if self.status in (self.CANCELLED, self.CLOSED, self.DRAFT):
            return
        lines = [line for line in self.lines.all() if not line.is_service]
        if all(line.delivered_qty >= line.quantity for line in lines):
            self.status = self.DELIVERED
        elif any(line.delivered_qty > 0 for line in lines):
            self.status = self.PARTIAL
        else:
            self.status = self.CONFIRMED
        self.save(update_fields=["status"])


class SalesOrderLine(models.Model):
    order = models.ForeignKey(SalesOrder, on_delete=models.CASCADE, related_name="lines")
    pole_model = models.ForeignKey(PoleModel, verbose_name=_("pole model"), on_delete=models.PROTECT,
                                   null=True, blank=True, related_name="+")
    item = models.ForeignKey(Item, verbose_name=_("item (lamp, panel, kit…)"), on_delete=models.PROTECT,
                             null=True, blank=True, related_name="+")
    service = models.CharField(_("service (installation, transport…)"), max_length=200, blank=True)
    quantity = models.DecimalField(_("quantity"), max_digits=12, decimal_places=3)
    unit_price = models.DecimalField(_("unit price (FCFA)"), max_digits=14, decimal_places=0)

    class Meta:
        verbose_name = _("sales order line")
        verbose_name_plural = _("sales order lines")
        ordering = ["id"]

    def __str__(self):
        return self.product_code or self.service

    @property
    def is_pole(self):
        return self.pole_model_id is not None

    @property
    def is_service(self):
        """Work or transport that is invoiced but never leaves the stock."""
        return self.pole_model_id is None and self.item_id is None

    @property
    def product(self):
        return self.pole_model if self.is_pole else self.item

    @property
    def product_code(self):
        p = self.product
        return p.code if p else ""

    @property
    def product_name(self):
        return self.service if self.is_service else self.product.name

    @property
    def amount(self):
        return self.quantity * self.unit_price

    @property
    def delivered_qty(self):
        if self.is_service:
            return self.quantity if self.order.status == SalesOrder.DELIVERED else ZERO
        return (self.delivery_lines.filter(delivery__status=Delivery.VALIDATED)
                .aggregate(t=Sum("quantity"))["t"] or ZERO)

    @property
    def remaining_qty(self):
        return max(self.quantity - self.delivered_qty, ZERO)


class Delivery(models.Model):
    """Delivery note (bon de livraison). Stock leaves and poles change to 'delivered' at validation."""

    DRAFT = "draft"
    VALIDATED = "validated"
    CANCELLED = "cancelled"
    STATUS_CHOICES = [(DRAFT, _("Draft")), (VALIDATED, _("Validated")), (CANCELLED, _("Cancelled"))]

    number = models.CharField(_("number"), max_length=30, unique=True)
    order = models.ForeignKey(SalesOrder, verbose_name=_("sales order"), on_delete=models.PROTECT, related_name="deliveries")
    date = models.DateField(_("delivery date"), default=timezone.localdate)
    location = models.ForeignKey(Location, verbose_name=_("items taken from"), on_delete=models.PROTECT)
    received_by = models.CharField(_("received by"), max_length=100, blank=True)
    vehicle = models.CharField(_("vehicle / driver"), max_length=100, blank=True)
    status = models.CharField(_("status"), max_length=10, choices=STATUS_CHOICES, default=DRAFT)
    notes = models.TextField(_("notes"), blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    validated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = _("delivery note")
        verbose_name_plural = _("delivery notes")
        ordering = ["-date", "-id"]

    def __str__(self):
        return self.number

    @property
    def total_value(self):
        return sum((line.quantity * line.so_line.unit_price for line in self.lines.all()), ZERO)


class DeliveryLine(models.Model):
    delivery = models.ForeignKey(Delivery, on_delete=models.CASCADE, related_name="lines")
    so_line = models.ForeignKey(SalesOrderLine, on_delete=models.PROTECT, related_name="delivery_lines")
    quantity = models.DecimalField(_("quantity delivered"), max_digits=12, decimal_places=3, default=0)
    poles = models.ManyToManyField(FinishedPole, verbose_name=_("poles (serial numbers)"), blank=True,
                                   related_name="delivery_lines")
    total_cost = models.DecimalField(_("cost of goods delivered (FCFA)"), max_digits=16, decimal_places=0, default=0)

    class Meta:
        verbose_name = _("delivery line")
        verbose_name_plural = _("delivery lines")
        ordering = ["id"]


class CustomerPayment(models.Model):
    METHOD_CHOICES = [
        ("cash", _("Cash")), ("transfer", _("Bank transfer")), ("cheque", _("Cheque")),
        ("mobile", _("Mobile money")),
    ]
    order = models.ForeignKey(SalesOrder, verbose_name=_("sales order"), on_delete=models.PROTECT, related_name="payments")
    date = models.DateField(_("payment date"), default=timezone.localdate)
    amount = models.DecimalField(_("amount (FCFA)"), max_digits=14, decimal_places=0)
    method = models.CharField(_("method"), max_length=10, choices=METHOD_CHOICES, default="cash")
    reference = models.CharField(_("reference"), max_length=50, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        verbose_name = _("customer payment")
        verbose_name_plural = _("customer payments")
        ordering = ["-date", "-id"]
