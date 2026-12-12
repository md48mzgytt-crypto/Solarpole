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


class PoleImportTests(TestCase):
    """Imported poles are bought finished and received straight into the finished pole stock."""

    def setUp(self):
        from catalogue.models import PoleModel
        from core.models import UserProfile
        User = get_user_model()
        self.boss = User.objects.create_user("boss", password="x")
        self.boss.profile.role = UserProfile.ADMIN
        self.boss.profile.save()
        self.operator = User.objects.create_user("op", password="x")
        self.store = Location.objects.create(code="PF", name="Produits finis", kind=Location.FINISHED)
        self.supplier = Supplier.objects.create(name="Yangzhou Poles", currency="USDT")
        self.conical = PoleModel.objects.create(code="CONIQUE-9M", name_fr="Conique 9 m",
                                                construction=PoleModel.IMPORTED)

    def _import(self, qty=3, price=D("180.50"), rate=D("610"), number="IMP-TEST-1"):
        from .models import PoleImport
        imp = PoleImport.objects.create(number=number, supplier=self.supplier, currency="USDT",
                                        exchange_rate=rate, location=self.store, created_by=self.boss,
                                        container_ref="MSCU1234567")
        imp.lines.create(pole_model=self.conical, quantity=qty, unit_price=price)
        return imp

    def test_receiving_creates_sellable_poles_at_converted_cost(self):
        from production.models import FinishedPole
        from sales.services import available_poles

        from .models import PoleImport
        from .pole_imports import receive_pole_import
        imp = self._import()
        poles = receive_pole_import(imp, self.boss)
        self.assertEqual(len(poles), 3)
        self.assertEqual(len({p.serial_no for p in poles}), 3)
        p = FinishedPole.objects.get(pk=poles[0].pk)
        # 180.50 USDT x 610 = 110 105 FCFA
        self.assertEqual(p.unit_cost, D("110105"))
        self.assertEqual(p.location, self.store)
        self.assertIsNone(p.order)
        self.assertTrue(p.is_imported)
        self.assertEqual(available_poles(self.conical).count(), 3)
        imp.refresh_from_db()
        self.assertEqual(imp.status, PoleImport.RECEIVED)

    def test_cannot_receive_twice_or_after_cancel(self):
        from .pole_imports import cancel_pole_import, receive_pole_import
        imp = self._import()
        receive_pole_import(imp, self.boss)
        with self.assertRaises(StockError):
            receive_pole_import(imp, self.boss)
        with self.assertRaises(StockError):
            cancel_pole_import(imp)
        other = self._import_other()
        cancel_pole_import(other)
        with self.assertRaises(StockError):
            receive_pole_import(other, self.boss)

    def _import_other(self):
        from .models import PoleImport
        imp = PoleImport.objects.create(number="IMP-TEST-2", supplier=self.supplier, currency="XAF",
                                        location=self.store, created_by=self.boss)
        imp.lines.create(pole_model=self.conical, quantity=1, unit_price=D("90000"))
        return imp

    def test_screen_typed_new_model_and_receive(self):
        from catalogue.models import PoleModel
        from core.models import AuditEntry
        from production.models import FinishedPole

        from .models import PoleImport
        self.client.force_login(self.boss)
        r = self.client.post("/purchasing/pole-imports/new/", {
            "supplier": self.supplier.pk, "date": "2026-12-12", "container_ref": "TGHU7654321",
            "location": self.store.pk, "currency": "USDT", "exchange_rate": "600", "notes": "",
            "lines-TOTAL_FORMS": "2", "lines-INITIAL_FORMS": "0", "lines-MIN_NUM_FORMS": "0",
            "lines-MAX_NUM_FORMS": "1000",
            "lines-0-pole_model": "Cylindrique 7 m", "lines-0-quantity": "2", "lines-0-unit_price": "100",
            "lines-1-pole_model": "", "lines-1-quantity": "", "lines-1-unit_price": "0",  # an unused row
        })
        imp = PoleImport.objects.get()
        self.assertRedirects(r, f"/purchasing/pole-imports/{imp.pk}/", fetch_redirect_response=False)
        new_model = PoleModel.objects.get(name_fr="Cylindrique 7 m")
        self.assertEqual(new_model.construction, PoleModel.IMPORTED)
        self.client.post(f"/purchasing/pole-imports/{imp.pk}/receive/")
        self.assertEqual(FinishedPole.objects.filter(pole_model=new_model, unit_cost=60000).count(), 2)
        self.assertTrue(AuditEntry.objects.filter(object_type="purchasing.poleimport", username="boss").exists())
        # The pole list and the pole page show where the pole came from.
        pole = FinishedPole.objects.first()
        self.assertContains(self.client.get("/production/poles/"), imp.number)
        self.assertContains(self.client.get(f"/production/poles/{pole.pk}/"), "TGHU7654321")

    def test_operator_sees_no_prices_and_cannot_receive(self):
        from .models import PoleImport
        imp = self._import()
        self.client.force_login(self.operator)
        page = self.client.get(f"/purchasing/pole-imports/{imp.pk}/")
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "110")
        self.assertNotContains(self.client.get("/purchasing/pole-imports/new/"), "exchange_rate")
        self.client.post(f"/purchasing/pole-imports/{imp.pk}/receive/")
        imp.refresh_from_db()
        self.assertEqual(imp.status, PoleImport.DRAFT)

    def test_missing_price_or_rate_blocks_receiving(self):
        from production.models import FinishedPole

        from .pole_imports import receive_pole_import
        with self.assertRaises(StockError):
            receive_pole_import(self._import(price=D("0")), self.boss)
        imp = self._import(rate=D("1"), number="IMP-TEST-3")
        with self.assertRaises(StockError):
            receive_pole_import(imp, self.boss)
        self.assertFalse(FinishedPole.objects.exists())
