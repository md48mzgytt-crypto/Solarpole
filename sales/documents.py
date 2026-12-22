"""Customer documents in the company's PDF format: pro forma, invoice, order confirmation, delivery note."""
from django.utils.translation import gettext as _

from core.models import CompanySettings
from core.pdf import Column, Document, sales_terms
from core.pdf_invoice import Invoice
from core.templatetags.sp import fcfa, qty

from .models import Delivery, SalesOrder


def customer_party(order, site=False):
    c = order.customer
    party = [(_("Addressed to"), c.name), (_("Contact"), c.contact_name), (_("Address"), c.address or order.delivery_address),
             (_("City"), c.city), (_("Tel."), c.phone), (_("Email"), c.email), (_("NIU"), c.niu),
             (_("Your reference"), order.customer_ref)]
    if site and order.delivery_address and order.delivery_address != c.address:
        party.append((_("Delivery site"), order.delivery_address))
    return party


def line_picture(line):
    """Photo of the pole model, or of the lamp sold; None when there is no photo."""
    if line.is_pole:
        photo = getattr(line.pole_model, "photo", None)
        return bytes(photo.data) if photo else None
    if line.item_id:
        variant = line.item.lamp_variants.select_related("series").first()
        if variant:
            photo = variant.photos.filter(is_hidden=False).order_by("position", "id").first() or variant.series.cover
            return bytes(photo.data) if photo else None
    return None


def _priced(order, title, number, date, reference, **extra):
    return Document(
        title=title, number=number, date=date, reference=reference, party=customer_party(order),
        columns=[Column(_("Reference"), 38), Column(_("Description"), 0), Column(_("Unit price FCFA"), 25, "right"),
                 Column(_("Quantity"), 21, "right"), Column(_("Total amount"), 31, "right")],
        rows=[[line_picture(line) or line.product_code, line.product_name, fcfa(line.unit_price), qty(line.quantity),
               fcfa(line.amount)] for line in order.lines.select_related("pole_model__photo", "item")],
        notes=order.notes, stamp=_("CANCELLED") if order.status == SalesOrder.CANCELLED else "", **extra)


def _totals(order, payments=False):
    total = fcfa(order.total)
    rows = [("", "FCFA", total), (_("TOTAL FCFA"), "TTC", total)]
    if payments and order.paid:
        rows += [(_("Already paid"), "FCFA", fcfa(order.paid)), (_("Still to pay"), "FCFA", fcfa(order.balance))]
    return rows


def proforma(order):
    return _priced(order, _("PRO FORMA INVOICE"), order.number, order.date, f"{_('QUOTE No.')} {order.number}",
                   terms=sales_terms(CompanySettings.get(), quote=True), totals=_totals(order))


def invoice(order):
    return Invoice(
        number=order.invoice_number, date=order.invoice_date, customer=order.customer.name,
        phone=order.customer.phone, niu=order.customer.niu, total=order.total,
        rows=[[line.product_name, qty(line.quantity), fcfa(line.unit_price), fcfa(line.amount)]
              for line in order.lines.select_related("pole_model", "item")],
        stamp=_("CANCELLED") if order.status == SalesOrder.CANCELLED else "")


def confirmation(order):
    return _priced(order, _("ORDER CONFIRMATION"), order.number, order.date, f"{_('ORDER No.')} {order.number}",
                   terms=sales_terms(CompanySettings.get()), totals=_totals(order, payments=True),
                   signatures=[_("The customer"), _("Signature and stamp")])


def delivery_note(delivery):
    order = delivery.order
    lines = (delivery.lines.filter(quantity__gt=0).select_related("so_line__pole_model__photo", "so_line__item")
             .prefetch_related("poles"))
    rows = []
    for line in lines:
        serials = ", ".join(p.serial_no for p in line.poles.all())
        rows.append([line_picture(line.so_line) or line.so_line.product_code, line.so_line.product_name, serials,
                     qty(line.quantity)])
    return Document(
        title=_("DELIVERY NOTE"), number=delivery.number, date=delivery.date,
        reference=f"{_('DELIVERY NOTE No.')} {delivery.number}  –  {_('Order')} {order.number}",
        party=customer_party(order, site=True),
        columns=[Column(_("Reference"), 38), Column(_("Description"), 0), Column(_("Serial numbers"), 52),
                 Column(_("Quantity"), 22, "right")],
        rows=rows, terms=[(_("Vehicle / driver"), delivery.vehicle), (_("Received by"), delivery.received_by)],
        notes=delivery.notes, signatures=[_("Delivered by"), _("Received in good condition by")],
        stamp="" if delivery.status == Delivery.VALIDATED else str(delivery.get_status_display()).upper())
