"""
Imported poles: finished poles bought abroad and received straight into pole stock.

* A pole import is prepared as a draft: supplier, container or batch, currency and exchange rate,
  and one line per pole model with the number of poles and the price of one pole.
* When the poles arrive, the import is received (by someone allowed to see costs, because the price
  becomes the cost of the poles). Each pole becomes a finished pole with its own serial number,
  in stock at the chosen location, ready to sell like a pole made in the workshop.
* Cost of one pole = unit price x exchange rate, rounded to the franc. Freight, customs and transport
  are not added (the client's choice, December 2026).
* Receiving is refused while a price is missing, or while a foreign currency still has the rate 1
  (an import prepared by an operator, who does not see prices, must be completed first).
* A received import cannot be changed or cancelled. A draft can be cancelled; it is kept for the record.
"""
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from core.models import DocumentSequence
from production.models import FinishedPole
from stock.services import StockError

from .models import PoleImport


@transaction.atomic
def receive_pole_import(pole_import, user, date=None):
    imp = PoleImport.objects.select_for_update().get(pk=pole_import.pk)
    if imp.status != PoleImport.DRAFT:
        raise StockError(_("This pole import is already received or cancelled."))
    lines = [line for line in imp.lines.select_related("pole_model") if line.quantity > 0]
    if not lines:
        raise StockError(_("Add at least one pole model with a number of poles before receiving."))
    if imp.exchange_rate is None or imp.exchange_rate <= 0 or (imp.currency != "XAF" and imp.exchange_rate == 1):
        raise StockError(_("Enter the exchange rate (FCFA for one %(c)s) before receiving.") % {"c": imp.currency})
    for line in lines:
        if line.unit_price <= 0:
            raise StockError(_("%(code)s: enter the price of one pole before receiving.") % {"code": line.pole_model.code})
    date = date or timezone.localdate()
    yymm = date.strftime("%y%m")
    created = []
    for line in lines:
        cost = line.unit_cost_xaf
        for _n in range(line.quantity):
            seq = DocumentSequence.next_number("SN", date).rsplit("-", 1)[1]
            created.append(FinishedPole.objects.create(
                serial_no=f"{line.pole_model.code}-{yymm}-{seq}", pole_model=line.pole_model, pole_import=imp,
                produced_on=date, unit_cost=cost, location=imp.location, qc_passed=True,
                note=_("Imported") + (f" — {imp.container_ref}" if imp.container_ref else ""),
            ))
    imp.status = PoleImport.RECEIVED
    imp.received_on = date
    imp.save(update_fields=["status", "received_on"])
    return created


@transaction.atomic
def cancel_pole_import(pole_import):
    imp = PoleImport.objects.select_for_update().get(pk=pole_import.pk)
    if imp.status != PoleImport.DRAFT:
        raise StockError(_("Only a draft pole import can be cancelled."))
    imp.status = PoleImport.CANCELLED
    imp.save(update_fields=["status"])
    return imp
