"""Purchase order in the company's PDF format."""
from django.utils.formats import number_format
from django.utils.translation import gettext as _

from core.pdf import Column, Document
from core.templatetags.sp import fcfa, qty

from .models import Currency, PurchaseOrder


def purchase_order(order):
    s = order.supplier
    xaf = order.currency == Currency.XAF
    unit = "FCFA" if xaf else order.currency

    def money(value):
        return fcfa(value) if xaf else number_format(value, 2, use_l10n=True, force_grouping=True)

    return Document(
        title=_("PURCHASE ORDER"), number=order.number, date=order.date,
        reference=f"{_('ORDER No.')} {order.number}",
        party=[(_("Addressed to"), s.name), (_("Contact"), s.contact_name), (_("Address"), s.address),
               (_("Country"), s.country), (_("Tel."), s.phone), (_("Email"), s.email), (_("NIU"), s.niu)],
        columns=[Column(_("Reference"), 34), Column(_("Description"), 0), Column(f"{_('Unit price')} {unit}", 28, "right"),
                 Column(_("Quantity"), 25, "right"), Column(_("Total amount"), 32, "right")],
        rows=[[line.item.code, line.item.name, money(line.unit_price), f"{qty(line.quantity)} {line.item.unit}",
               money(line.amount)] for line in order.lines.select_related("item")],
        terms=[(_("Expected"), f"{order.expected_date:%d/%m/%Y}" if order.expected_date else ""),
               (_("Issued by"), order.created_by.get_full_name() or order.created_by.username)],
        totals=[(_("TOTAL"), unit, money(order.total))], notes=order.notes, signatures=["", _("Signature and stamp")],
        stamp=_("CANCELLED") if order.status == PurchaseOrder.CANCELLED else "")
