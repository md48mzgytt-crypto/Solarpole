"""
Receipt validation and landed-cost allocation.

Landed costs (freight + customs + transit + other, in FCFA) are spread over the
receipt lines in proportion to each line's goods value in FCFA. If all lines have
zero value, they are spread by quantity instead.

    landed_unit_cost = unit_price * exchange_rate + (line share of landed costs) / quantity
"""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from core.models import DocumentSequence
from stock.models import MovementKind
from stock.services import StockError, post_in

from .models import PurchaseOrder, Receipt

ZERO = Decimal("0")
COST_Q = Decimal("0.0001")


def compute_landed_costs(receipt):
    """Returns {line_id: landed_unit_cost} without saving."""
    lines = [line for line in receipt.lines.all() if line.quantity > 0]
    rate = receipt.exchange_rate or Decimal("1")
    extra = receipt.landed_costs_total
    values = {line.id: line.quantity * line.unit_price * rate for line in lines}
    total_value = sum(values.values(), ZERO)
    total_qty = sum((line.quantity for line in lines), ZERO)
    result = {}
    for line in lines:
        if total_value > 0:
            share = extra * values[line.id] / total_value
        elif total_qty > 0:
            share = extra * line.quantity / total_qty
        else:
            share = ZERO
        unit = line.unit_price * rate + share / line.quantity
        result[line.id] = unit.quantize(COST_Q, ROUND_HALF_UP)
    return result


@transaction.atomic
def create_receipt_from_order(order: PurchaseOrder, user, location):
    if not order.can_receive:
        raise StockError(_("This order cannot be received in its current status."))
    receipt = Receipt.objects.create(
        number=DocumentSequence.next_number("REC"), order=order, location=location,
        exchange_rate=order.exchange_rate, created_by=user,
    )
    for po_line in order.lines.select_related("item"):
        remaining = po_line.remaining_qty
        if remaining > 0:
            receipt.lines.create(po_line=po_line, item=po_line.item, quantity=remaining,
                                 unit_price=po_line.unit_price)
    return receipt


@transaction.atomic
def validate_receipt(receipt: Receipt, user):
    receipt = Receipt.objects.select_for_update().get(pk=receipt.pk)
    if receipt.status != Receipt.DRAFT:
        raise StockError(_("This receipt is already validated."))
    lines = list(receipt.lines.select_related("item", "po_line"))
    if not any(line.quantity > 0 for line in lines):
        raise StockError(_("Enter at least one received quantity."))
    for line in lines:
        if line.quantity < 0:
            raise StockError(_("Quantities cannot be negative."))
        if line.quantity > line.po_line.remaining_qty:
            raise StockError(
                _("%(item)s: received quantity %(qty)s is more than the %(rem)s still expected on the order.")
                % {"item": line.item.code, "qty": line.quantity.normalize(), "rem": line.po_line.remaining_qty.normalize()}
            )
    costs = compute_landed_costs(receipt)
    for line in lines:
        if line.quantity <= 0:
            continue
        line.landed_unit_cost = costs[line.id]
        line.save(update_fields=["landed_unit_cost"])
        post_in(item=line.item, location=receipt.location, quantity=line.quantity,
                kind=MovementKind.RECEIPT, user=user, unit_cost=line.landed_unit_cost,
                date=receipt.date, reference=receipt.number, lot=line.lot,
                note=receipt.order.number)
    receipt.status = Receipt.VALIDATED
    receipt.validated_at = timezone.now()
    receipt.save(update_fields=["status", "validated_at"])
    receipt.order.refresh_status()
    return receipt
