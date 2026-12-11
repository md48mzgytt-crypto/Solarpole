from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.test import TestCase

from catalogue.models import Category, Item
from core.models import DocumentSequence
from stock.models import Location
from stock.services import StockError, qty_on_hand

from .models import PurchaseOrder, Receipt, Supplier
from .services import compute_landed_costs, create_receipt_from_order, validate_receipt


class ReceiptTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("op", password="x")
        cat = Category.objects.create(code="SOL", name_fr="Solaire")
        self.panel = Item.objects.create(code="PAN-200", name_fr="Panneau 200 Wc", category=cat)
        self.battery = Item.objects.create(code="BAT-100", name_fr="Batterie", category=cat)
        self.loc = Location.objects.create(code="MAG", name="Magasin")
        self.supplier = Supplier.objects.create(name="Shenzhen Solar", currency="USD")
        self.po = PurchaseOrder.objects.create(
            number="BC-TEST-1", supplier=self.supplier, currency="USD", exchange_rate=D("600"),
            status=PurchaseOrder.SENT, created_by=self.user,
        )
        # Goods value in FCFA: panels 10 x 50 USD x 600 = 300 000 ; batteries 10 x 150 x 600 = 900 000
        self.po.lines.create(item=self.panel, quantity=10, unit_price=D("50"))
        self.po.lines.create(item=self.battery, quantity=10, unit_price=D("150"))

    def test_landed_costs_spread_by_value(self):
        r = create_receipt_from_order(self.po, self.user, self.loc)
        r.freight = D("120000")  # 25 % to panels, 75 % to batteries
        r.customs = D("0")
        r.save()
        costs = compute_landed_costs(r)
        by_item = {line.item.code: costs[line.id] for line in r.lines.all()}
        # panel: 30 000 + 30 000/10 = 33 000 ; battery: 90 000 + 90 000/10 = 99 000
        self.assertEqual(by_item["PAN-200"], D("33000"))
        self.assertEqual(by_item["BAT-100"], D("99000"))

    def test_validate_receipt_updates_stock_cmup_and_po_status(self):
        r = create_receipt_from_order(self.po, self.user, self.loc)
        r.freight = D("120000")
        r.save()
        validate_receipt(r, self.user)
        self.panel.refresh_from_db()
        self.assertEqual(qty_on_hand(self.panel), 10)
        self.assertEqual(self.panel.avg_cost, D("33000"))
        self.po.refresh_from_db()
        self.assertEqual(self.po.status, PurchaseOrder.RECEIVED)
        r.refresh_from_db()
        self.assertEqual(r.status, Receipt.VALIDATED)
        self.assertEqual(r.total_value_xaf, D("1320000"))

    def test_partial_receipt(self):
        r = create_receipt_from_order(self.po, self.user, self.loc)
        line = r.lines.get(item=self.battery)
        line.quantity = D("4")
        line.save()
        validate_receipt(r, self.user)
        self.po.refresh_from_db()
        self.assertEqual(self.po.status, PurchaseOrder.PARTIAL)
        r2 = create_receipt_from_order(self.po, self.user, self.loc)
        self.assertEqual(r2.lines.count(), 1)
        self.assertEqual(r2.lines.get().quantity, D("6"))

    def test_over_receipt_refused(self):
        r = create_receipt_from_order(self.po, self.user, self.loc)
        line = r.lines.get(item=self.panel)
        line.quantity = D("11")
        line.save()
        with self.assertRaises(StockError):
            validate_receipt(r, self.user)
        self.assertEqual(qty_on_hand(self.panel), 0)

    def test_draft_order_cannot_be_received(self):
        self.po.status = PurchaseOrder.DRAFT
        self.po.save()
        with self.assertRaises(StockError):
            create_receipt_from_order(self.po, self.user, self.loc)

    def test_supplier_balance(self):
        inv = self.supplier.invoices.create(number="F1", amount=D("500000"), created_by=self.user)
        inv.payments.create(amount=D("200000"), created_by=self.user)
        self.assertEqual(self.supplier.balance_due, D("300000"))
        self.assertEqual(inv.balance, D("300000"))


class NumberingTests(TestCase):
    def test_sequential_numbers(self):
        a = DocumentSequence.next_number("BC")
        b = DocumentSequence.next_number("BC")
        self.assertTrue(a.endswith("-0001"))
        self.assertTrue(b.endswith("-0002"))


class ReceiptCancelTests(ReceiptTests):
    def test_draft_receipt_is_cancelled_not_deleted(self):
        r = create_receipt_from_order(self.po, self.user, self.loc)
        self.client.force_login(self.user)
        resp = self.client.post(f"/purchasing/receipts/{r.pk}/", {"cancel": "1"})
        self.assertEqual(resp.status_code, 302)
        r.refresh_from_db()  # still there
        self.assertEqual(r.status, Receipt.CANCELLED)
        self.assertEqual(qty_on_hand(self.panel), 0)
        with self.assertRaises(StockError):
            validate_receipt(r, self.user)
        # The goods can still be received on a new receipt.
        r2 = create_receipt_from_order(self.po, self.user, self.loc)
        self.assertEqual(r2.lines.get(item=self.panel).quantity, 10)
