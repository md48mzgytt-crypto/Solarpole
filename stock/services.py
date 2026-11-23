"""
Stock posting rules. Every quantity change goes through these functions,
so the weighted average cost (CMUP) and the stock card stay consistent.

CMUP rule (recalculated on every inbound movement that carries a purchase cost):

    CMUP_new = (Q_stock * CMUP_old + Q_in * unit_cost_in) / (Q_stock + Q_in)

Q_stock is the quantity across all locations. If Q_stock <= 0, CMUP_new = unit_cost_in.
Outbound movements are valued at the current CMUP and do not change it.
"""
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from django.utils.translation import gettext as _

from catalogue.models import Item
from core.models import CompanySettings

from .models import InventoryCount, Location, MovementKind, StockMovement

ZERO = Decimal("0")
COST_Q = Decimal("0.0001")

# Inbound kinds that bring a new cost and therefore update the CMUP.
COSTED_IN_KINDS = {MovementKind.RECEIPT, MovementKind.OPENING, MovementKind.PROD_OUTPUT}


class StockError(Exception):
    pass


def qty_on_hand(item, location=None):
    qs = StockMovement.objects.filter(item=item)
    if location is not None:
        qs = qs.filter(location=location)
    return qs.aggregate(t=Sum("quantity"))["t"] or ZERO


def _lock_item(item):
    return Item.objects.select_for_update().get(pk=item.pk)


@transaction.atomic
def post_in(*, item, location, quantity, kind, user, unit_cost=None, date=None,
            reference="", lot="", serial_no="", note=""):
    quantity = Decimal(quantity)
    if quantity <= 0:
        raise StockError(_("Quantity must be greater than zero."))
    item = _lock_item(item)
    on_hand = qty_on_hand(item)

    if kind in COSTED_IN_KINDS:
        if unit_cost is None:
            raise StockError(_("A unit cost is required for this movement."))
        unit_cost = Decimal(unit_cost)
        if on_hand <= 0:
            new_avg = unit_cost
        else:
            new_avg = (on_hand * item.avg_cost + quantity * unit_cost) / (on_hand + quantity)
        item.avg_cost = new_avg.quantize(COST_Q, ROUND_HALF_UP)
        item.save(update_fields=["avg_cost"])
    else:
        # Returns, positive adjustments, transfers in: valued at current CMUP, CMUP unchanged.
        unit_cost = item.avg_cost if unit_cost is None else Decimal(unit_cost)

    return StockMovement.objects.create(
        date=date or timezone.localdate(), kind=kind, item=item, location=location,
        quantity=quantity, unit_cost=Decimal(unit_cost).quantize(COST_Q),
        avg_cost_after=item.avg_cost, reference=reference, lot=lot, serial_no=serial_no,
        note=note, user=user,
    )


@transaction.atomic
def post_out(*, item, location, quantity, kind, user, date=None,
             reference="", lot="", serial_no="", note=""):
    quantity = Decimal(quantity)
    if quantity <= 0:
        raise StockError(_("Quantity must be greater than zero."))
    item = _lock_item(item)
    available = qty_on_hand(item, location)
    if quantity > available and not CompanySettings.get().allow_negative_stock:
        raise StockError(
            _("Not enough stock of %(item)s in %(loc)s: %(avail)s available, %(qty)s requested.")
            % {"item": item.code, "loc": location.code, "avail": available.normalize(), "qty": quantity.normalize()}
        )
    return StockMovement.objects.create(
        date=date or timezone.localdate(), kind=kind, item=item, location=location,
        quantity=-quantity, unit_cost=item.avg_cost, avg_cost_after=item.avg_cost,
        reference=reference, lot=lot, serial_no=serial_no, note=note, user=user,
    )


@transaction.atomic
def transfer(*, item, from_location, to_location, quantity, user, date=None, reference="", note=""):
    if from_location == to_location:
        raise StockError(_("Source and destination locations must be different."))
    out = post_out(item=item, location=from_location, quantity=quantity, kind=MovementKind.TRANSFER_OUT,
                   user=user, date=date, reference=reference, note=note)
    post_in(item=item, location=to_location, quantity=quantity, kind=MovementKind.TRANSFER_IN,
            user=user, date=date, reference=reference, note=note, unit_cost=out.unit_cost)
    return out


@transaction.atomic
def adjust(*, item, location, difference, user, date=None, reference="", note=""):
    """Signed adjustment (inventory difference)."""
    difference = Decimal(difference)
    if difference == 0:
        return None
    if difference > 0:
        return post_in(item=item, location=location, quantity=difference, kind=MovementKind.ADJUSTMENT,
                       user=user, date=date, reference=reference, note=note)
    return post_out(item=item, location=location, quantity=-difference, kind=MovementKind.ADJUSTMENT,
                    user=user, date=date, reference=reference, note=note)


@transaction.atomic
def prepare_inventory(count: InventoryCount, items=None):
    """Fills the count sheet with every active item and its system quantity."""
    from catalogue.models import Item as ItemModel

    count.lines.all().delete()
    items = items if items is not None else ItemModel.objects.filter(is_active=True)
    for item in items:
        count.lines.create(item=item, expected_qty=qty_on_hand(item, count.location))


@transaction.atomic
def validate_inventory(count: InventoryCount, user):
    count = InventoryCount.objects.select_for_update().get(pk=count.pk)
    if count.status != InventoryCount.DRAFT:
        raise StockError(_("This inventory count is already validated."))
    for line in count.lines.select_related("item"):
        if line.counted_qty is None:
            continue
        # Re-read the system quantity at validation time, in case stock moved since the sheet was printed.
        current = qty_on_hand(line.item, count.location)
        diff = line.counted_qty - current
        if diff != 0:
            adjust(item=line.item, location=count.location, difference=diff, user=user, date=count.date,
                   reference=count.number, note=line.reason or _("Inventory difference"))
    count.status = InventoryCount.VALIDATED
    count.save(update_fields=["status"])
    return count


def stock_card(item, location=None, date_from=None, date_to=None):
    """Movements in chronological order with a running balance."""
    qs = StockMovement.objects.filter(item=item).select_related("location", "user")
    if location is not None:
        qs = qs.filter(location=location)
    opening = ZERO
    if date_from:
        opening = qs.filter(date__lt=date_from).aggregate(t=Sum("quantity"))["t"] or ZERO
        qs = qs.filter(date__gte=date_from)
    if date_to:
        qs = qs.filter(date__lte=date_to)
    rows, balance = [], opening
    for m in qs.order_by("date", "id"):
        balance += m.quantity
        rows.append((m, balance))
    return opening, rows


def stock_by_location(item):
    data = (StockMovement.objects.filter(item=item).values("location").annotate(qty=Sum("quantity"))
            .order_by("location"))
    locs = {loc.pk: loc for loc in Location.objects.all()}
    return [(locs[d["location"]], d["qty"]) for d in data if d["qty"] != 0]
