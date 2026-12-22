"""
Sales rules.

* An order is confirmed before anything can be delivered.
* A delivery note is prepared from the quantities still to deliver, then validated.
  At validation, for each line:
    - pole lines: the poles chosen (by serial number) must be in stock, have passed the quality check,
      be of the ordered model and not already delivered. They change to 'delivered'; the cost of the line
      is the sum of their actual production cost.
    - item lines (lamps, panels, kits…): the quantity leaves stock from the delivery location as a
      'Customer delivery' movement, valued at the current CMUP (the CMUP itself does not change).
  Nobody can deliver more than is still to deliver on the order.
* Margin = value delivered at the order's selling prices − cost of what was delivered.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from core.models import DocumentSequence
from production.models import FinishedPole
from stock.models import MovementKind
from stock.services import StockError, post_out

from .models import Delivery, SalesOrder

ZERO = Decimal("0")


def available_poles(pole_model, exclude_delivery=None):
    """Poles of this model that can be delivered: in stock, quality check passed, not on another open delivery."""
    qs = FinishedPole.objects.filter(pole_model=pole_model, status=FinishedPole.IN_STOCK, qc_passed=True)
    busy = Delivery.objects.filter(status=Delivery.DRAFT)
    if exclude_delivery is not None:
        busy = busy.exclude(pk=exclude_delivery.pk)
    qs = qs.exclude(delivery_lines__delivery__in=busy)
    return qs.order_by("produced_on", "serial_no").distinct()


@transaction.atomic
def confirm(order):
    order = SalesOrder.objects.select_for_update().get(pk=order.pk)
    if order.status != SalesOrder.DRAFT:
        raise StockError(_("Only a draft order can be confirmed."))
    if not order.lines.exists():
        raise StockError(_("Add at least one line before confirming."))
    order.status = SalesOrder.CONFIRMED
    order.save(update_fields=["status"])
    order.refresh_status()  # an order of services only has nothing to deliver
    return order


@transaction.atomic
def create_invoice(order):
    """Gives the order its invoice number (FA-year-number), once."""
    order = SalesOrder.objects.select_for_update().get(pk=order.pk)
    if order.invoice_number:
        return order
    if not order.can_invoice:
        raise StockError(_("Confirm the order before creating its invoice. A closed or cancelled order cannot be invoiced."))
    order.invoice_date = timezone.localdate()
    order.invoice_number = DocumentSequence.next_number("FA", order.invoice_date)
    order.save(update_fields=["invoice_number", "invoice_date"])
    return order


@transaction.atomic
def cancel(order):
    order = SalesOrder.objects.select_for_update().get(pk=order.pk)
    if not order.can_cancel:
        raise StockError(_("An order that has been delivered, even partly, cannot be cancelled. Close it instead."))
    for d in order.deliveries.filter(status=Delivery.DRAFT):
        d.status = Delivery.CANCELLED
        d.save(update_fields=["status"])
    order.status = SalesOrder.CANCELLED
    order.save(update_fields=["status"])
    return order


@transaction.atomic
def close(order):
    order = SalesOrder.objects.select_for_update().get(pk=order.pk)
    if order.status != SalesOrder.PARTIAL:
        raise StockError(_("Only a partly delivered order can be closed."))
    order.status = SalesOrder.CLOSED
    order.save(update_fields=["status"])
    return order


@transaction.atomic
def create_delivery(order, user, location):
    """Draft delivery note with every quantity still to deliver; poles are pre-selected, oldest first."""
    if not order.can_deliver:
        raise StockError(_("This order cannot be delivered in its current status."))
    if order.deliveries.filter(status=Delivery.DRAFT).exists():
        raise StockError(_("A draft delivery note already exists for this order. Validate or cancel it first."))
    delivery = Delivery.objects.create(
        number=DocumentSequence.next_number("BL"), order=order, location=location,
        created_by=user,
    )
    for so_line in order.lines.select_related("pole_model", "item"):
        remaining = so_line.remaining_qty
        if so_line.is_service or remaining <= 0:
            continue
        if so_line.is_pole:
            poles = list(available_poles(so_line.pole_model, exclude_delivery=delivery)[: int(remaining)])
            line = delivery.lines.create(so_line=so_line, quantity=len(poles))
            line.poles.set(poles)
        else:
            delivery.lines.create(so_line=so_line, quantity=remaining)
    return delivery


@transaction.atomic
def cancel_delivery(delivery):
    delivery = Delivery.objects.select_for_update().get(pk=delivery.pk)
    if delivery.status != Delivery.DRAFT:
        raise StockError(_("Only a draft delivery note can be cancelled."))
    delivery.status = Delivery.CANCELLED
    delivery.save(update_fields=["status"])
    return delivery


@transaction.atomic
def validate_delivery(delivery, user):
    delivery = Delivery.objects.select_for_update().get(pk=delivery.pk)
    if delivery.status != Delivery.DRAFT:
        raise StockError(_("This delivery note is already validated or cancelled."))
    order = SalesOrder.objects.select_for_update().get(pk=delivery.order_id)
    if not order.can_deliver:
        raise StockError(_("This order cannot be delivered in its current status."))
    lines = list(delivery.lines.select_related("so_line__pole_model", "so_line__item"))
    if not any(line.quantity > 0 for line in lines):
        raise StockError(_("Enter at least one quantity to deliver."))

    for line in lines:
        so = line.so_line
        if line.quantity < 0:
            raise StockError(_("Quantities cannot be negative."))
        if line.quantity > so.remaining_qty:
            raise StockError(
                _("%(code)s: %(qty)s to deliver is more than the %(rem)s still to deliver on the order.")
                % {"code": so.product_code, "qty": line.quantity.normalize(), "rem": so.remaining_qty.normalize()}
            )
        if so.is_pole:
            poles = list(FinishedPole.objects.select_for_update().filter(pk__in=line.poles.values("pk")))
            if line.quantity != line.quantity.to_integral_value() or len(poles) != int(line.quantity):
                raise StockError(_("%(code)s: choose exactly one serial number for each pole delivered.")
                                 % {"code": so.product_code})
            for p in poles:
                if p.pole_model_id != so.pole_model_id:
                    raise StockError(_("Pole %(sn)s is not a %(code)s.") % {"sn": p.serial_no, "code": so.product_code})
                if p.status != FinishedPole.IN_STOCK:
                    raise StockError(_("Pole %(sn)s is not in stock any more.") % {"sn": p.serial_no})
                if not p.qc_passed:
                    raise StockError(_("Pole %(sn)s failed the quality check and cannot be delivered.")
                                     % {"sn": p.serial_no})

    for line in lines:
        if line.quantity <= 0:
            continue
        so = line.so_line
        if so.is_pole:
            cost = ZERO
            for p in line.poles.all():
                p.status = FinishedPole.DELIVERED
                p.save(update_fields=["status"])
                cost += p.unit_cost
        else:
            m = post_out(item=so.item, location=delivery.location, quantity=line.quantity,
                         kind=MovementKind.DELIVERY, user=user, date=delivery.date,
                         reference=delivery.number, note=f"{order.number} {order.customer.name}"[:255])
            cost = line.quantity * m.unit_cost
        line.total_cost = cost.quantize(Decimal("1"), ROUND_HALF_UP)
        line.save(update_fields=["total_cost"])

    delivery.status = Delivery.VALIDATED
    delivery.validated_at = timezone.now()
    delivery.save(update_fields=["status", "validated_at"])
    order.refresh_status()
    return delivery
