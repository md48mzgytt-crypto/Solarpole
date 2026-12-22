"""Inventory count sheet in the company's PDF format."""
from django.utils.translation import gettext as _

from core.pdf import Column, Document


def count_sheet(count):
    return Document(
        title=_("Inventory count sheet").upper(), number=count.number, date=count.date,
        reference=f"{_('INVENTORY No.')} {count.number}", party=[(_("Location"), count.location)],
        columns=[Column(_("Code"), 34), Column(_("Item"), 0), Column(_("Unit"), 16), Column(_("Counted"), 26),
                 Column(_("Remarks"), 42)],
        rows=[[line.item.code, line.item.name, line.item.unit, "", ""] for line in count.lines.select_related("item")],
        signatures=[_("Counted by"), _("Checked by")])
