"""
Production rules.

Standard cost per pole (CST-01) = BOM materials at current CMUP
                                + paint planned from the drawing at current CMUP
                                + standard hours x workstation rates
                                + overhead (percentage of direct cost, or fixed per pole).

Actual cost of an order (CST-02), frozen at completion:
    materials issued (at CMUP at the time of issue, less returns)
  + paint actually used (litres entered at completion x CMUP)
  + actual hours x rates + overhead + extra costs.
Actual cost per pole = total / poles produced.
"""
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from core.models import DocumentSequence
from stock.models import MovementKind
from stock.services import StockError, post_in, post_out, qty_on_hand

from .models import (BOM_HOURS_FIELD, CostSettings, FinishedPole, OrderLabour, OrderMaterial, OrderPaint,
                     PolePaintUsage, ProductionOrder, Workstation)

ZERO = Decimal("0")
Q3 = Decimal("0.001")


def _r(v):
    return Decimal(v).quantize(Decimal("1"), ROUND_HALF_UP)


def standard_cost(pole_model, bom=None):
    bom = bom or pole_model.current_bom
    cs = CostSettings.get()
    materials = ZERO
    lines = []
    if bom:
        for line in bom.lines.select_related("item"):
            value = line.quantity * line.item.avg_cost
            materials += value
            lines.append((line, value))
    paint = ZERO
    for p in pole_model.paint_plan():
        if p["item"] is not None:
            paint += p["litres"] * p["item"].avg_cost
    labour = ZERO
    hours = []
    for ws in Workstation:
        h = getattr(bom, BOM_HOURS_FIELD[ws]) if bom else ZERO
        cost = h * cs.rate(ws.value)
        labour += cost
        hours.append((ws.label, h, cs.rate(ws.value), cost))
    direct = materials + paint + labour
    overhead = cs.overhead(direct, 1)
    return {"materials": _r(materials), "paint": _r(paint), "labour": _r(labour), "overhead": _r(overhead),
            "total": _r(direct + overhead), "lines": lines, "hours": hours, "bom": bom}


@transaction.atomic
def create_order(*, pole_model, quantity, user, source_location, output_location, planned_start=None,
                 planned_end=None, notes=""):
    bom = pole_model.current_bom
    if bom is None or not bom.lines.exists():
        raise StockError(_("This pole model has no bill of materials yet. Enter it before planning production."))
    if quantity <= 0:
        raise StockError(_("Quantity must be greater than zero."))
    start = planned_start or timezone.localdate()
    order = ProductionOrder.objects.create(
        number=DocumentSequence.next_number("OF", start), pole_model=pole_model, bom=bom, quantity=quantity,
        planned_start=start, planned_end=planned_end, source_location=source_location,
        output_location=output_location, notes=notes, created_by=user,
    )
    build_lines(order)
    return order


def build_lines(order):
    """(Re)creates planned material, labour and paint lines from the BOM, the drawing and the quantity."""
    q = Decimal(order.quantity)
    order.materials.all().delete()
    order.labour.all().delete()
    order.paints.all().delete()
    for line in order.bom.lines.select_related("item"):
        OrderMaterial.objects.create(order=order, item=line.item, planned_qty=(line.quantity * q).quantize(Q3))
    for ws in Workstation:
        h = getattr(order.bom, BOM_HOURS_FIELD[ws])
        OrderLabour.objects.create(order=order, workstation=ws.value, planned_hours=h * q)
    for p in order.pole_model.paint_plan():
        OrderPaint.objects.create(order=order, coat=p["coat"], color_hex=p["color_hex"], color_label=p["label"],
                                  item=p["item"], planned_litres=(p["litres"] * q).quantize(Q3))


def shortages(order):
    """Materials (and paint) not available in the source location for the planned quantities."""
    out = []
    needs = {}
    for m in order.materials.select_related("item"):
        needs[m.item] = needs.get(m.item, ZERO) + max(m.planned_qty - m.issued_qty, ZERO)
    if order.status in (ProductionOrder.DRAFT, ProductionOrder.RELEASED):
        for p in order.paints.select_related("item"):
            if p.item is not None:
                needs[p.item] = needs.get(p.item, ZERO) + p.planned_litres
    for item, need in needs.items():
        avail = qty_on_hand(item, order.source_location)
        if need > avail:
            out.append({"item": item, "needed": need, "available": avail, "missing": need - avail})
    return out


@transaction.atomic
def release(order):
    order.refresh_from_db()
    if order.status != ProductionOrder.DRAFT:
        raise StockError(_("Only a draft order can be released."))
    order.std_unit_cost = standard_cost(order.pole_model, order.bom)["total"]
    order.status = ProductionOrder.RELEASED
    order.save(update_fields=["std_unit_cost", "status"])
    return shortages(order)


def _issue(order, material, qty, user, date):
    m = post_out(item=material.item, location=order.source_location, quantity=qty, kind=MovementKind.PROD_ISSUE,
                 user=user, date=date, reference=order.number, note=str(order.pole_model.code))
    material.issued_qty += qty
    material.issued_value += qty * m.unit_cost
    material.save(update_fields=["issued_qty", "issued_value"])


@transaction.atomic
def start(order, user, date=None, quantities=None):
    """Issues the materials from stock (planned quantities unless adjusted). All or nothing."""
    order = ProductionOrder.objects.select_for_update().get(pk=order.pk)
    if order.status != ProductionOrder.RELEASED:
        raise StockError(_("Release the order before starting it."))
    date = date or timezone.localdate()
    quantities = quantities or {}
    for material in order.materials.select_related("item"):
        qty = Decimal(quantities.get(material.pk, material.planned_qty))
        if qty > 0:
            _issue(order, material, qty, user, date)
    order.status = ProductionOrder.IN_PROGRESS
    order.started_on = date
    order.save(update_fields=["status", "started_on"])
    return order


@transaction.atomic
def issue_extra(order, item, qty, user, date=None, note=""):
    order.refresh_from_db()
    if order.status != ProductionOrder.IN_PROGRESS:
        raise StockError(_("Materials can only be added to an order in progress."))
    material, _c = OrderMaterial.objects.get_or_create(order=order, item=item)
    _issue(order, material, Decimal(qty), user, date or timezone.localdate())


@transaction.atomic
def return_material(order, material, qty, user, date=None):
    order.refresh_from_db()
    qty = Decimal(qty)
    if order.status != ProductionOrder.IN_PROGRESS:
        raise StockError(_("Materials can only be returned while the order is in progress."))
    if qty <= 0 or qty > material.issued_qty:
        raise StockError(_("You cannot return more than was issued."))
    avg_issue = material.issued_value / material.issued_qty
    post_in(item=material.item, location=order.source_location, quantity=qty, kind=MovementKind.PROD_RETURN,
            unit_cost=avg_issue, user=user, date=date or timezone.localdate(), reference=order.number)
    material.issued_qty -= qty
    material.issued_value -= qty * avg_issue
    material.save(update_fields=["issued_qty", "issued_value"])


@transaction.atomic
def complete(order, user, *, qty_produced, actual_hours, paint_litres, qty_scrapped=0, date=None,
             failed_qc=0):
    """
    actual_hours: {labour_line_id: hours}; paint_litres: {paint_line_id: litres actually used}.
    Paint is taken out of stock now, then shared equally between the poles produced.
    """
    order = ProductionOrder.objects.select_for_update().get(pk=order.pk)
    if order.status != ProductionOrder.IN_PROGRESS:
        raise StockError(_("Only an order in progress can be completed."))
    qty_produced = int(qty_produced)
    if qty_produced <= 0:
        raise StockError(_("Enter the number of poles produced."))
    if qty_produced + int(qty_scrapped) > order.quantity:
        raise StockError(_("Produced + scrapped poles cannot exceed the order quantity."))
    date = date or timezone.localdate()
    cs = CostSettings.get()

    # Paint actually used
    paint_cost = ZERO
    paint_lines = list(order.paints.select_related("item"))
    for p in paint_lines:
        litres = Decimal(paint_litres.get(p.pk, p.planned_litres) or 0)
        if litres < 0:
            raise StockError(_("Paint quantities cannot be negative."))
        p.actual_litres = litres
        if p.item is not None and litres > 0:
            m = post_out(item=p.item, location=order.source_location, quantity=litres, kind=MovementKind.PROD_ISSUE,
                         user=user, date=date, reference=order.number,
                         note=_("Paint coat %(n)s") % {"n": p.coat})
            p.unit_cost = m.unit_cost
        paint_cost += litres * p.unit_cost
        p.save(update_fields=["actual_litres", "unit_cost"])

    labour_cost = ZERO
    for lab in order.labour.all():
        lab.actual_hours = Decimal(actual_hours.get(lab.pk, lab.planned_hours) or 0)
        lab.rate = cs.rate(lab.workstation)
        lab.save(update_fields=["actual_hours", "rate"])
        labour_cost += lab.actual_hours * lab.rate

    materials = order.issued_value
    extras = sum((e.amount for e in order.extras.all()), ZERO)
    direct = materials + paint_cost + labour_cost
    overhead = cs.overhead(direct, qty_produced)
    total = direct + overhead + extras
    unit = _r(total / qty_produced)

    order.cost_materials, order.cost_paint, order.cost_labour = _r(materials), _r(paint_cost), _r(labour_cost)
    order.cost_overhead, order.cost_extras = _r(overhead), _r(extras)
    order.unit_cost = unit
    order.qty_produced, order.qty_scrapped = qty_produced, int(qty_scrapped)
    order.status = ProductionOrder.COMPLETED
    order.completed_on = date
    order.save()

    yymm = date.strftime("%y%m")
    for n in range(qty_produced):
        seq = DocumentSequence.next_number("SN", date).rsplit("-", 1)[1]
        pole = FinishedPole.objects.create(
            serial_no=f"{order.pole_model.code}-{yymm}-{seq}", pole_model=order.pole_model, order=order,
            produced_on=date, unit_cost=unit, location=order.output_location, qc_passed=n >= int(failed_qc),
        )
        for p in paint_lines:
            litres = (p.actual_litres / qty_produced).quantize(Q3)
            PolePaintUsage.objects.create(pole=pole, coat=p.coat, color_hex=p.color_hex, color_label=p.color_label,
                                          item=p.item, litres=litres, cost=_r(litres * p.unit_cost))
    return order


@transaction.atomic
def cancel(order):
    order.refresh_from_db()
    if order.status not in (ProductionOrder.DRAFT, ProductionOrder.RELEASED):
        raise StockError(_("An order that has started cannot be cancelled: return the materials, then complete it."))
    order.status = ProductionOrder.CANCELLED
    order.save(update_fields=["status"])
