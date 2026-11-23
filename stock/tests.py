from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.test import TestCase

from catalogue.models import Category, Item

from .models import InventoryCount, Location, MovementKind
from .services import (StockError, adjust, post_in, post_out, prepare_inventory, qty_on_hand,
                       stock_card, transfer, validate_inventory)


class StockServiceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("op", password="x")
        cat = Category.objects.create(code="BAT", name_fr="Batteries")
        self.item = Item.objects.create(code="BAT-100", name_fr="Batterie 100Ah", category=cat)
        self.mag = Location.objects.create(code="MAG", name="Magasin")
        self.atl = Location.objects.create(code="ATL", name="Atelier")

    def receive(self, qty, cost, loc=None):
        return post_in(item=self.item, location=loc or self.mag, quantity=qty, unit_cost=cost,
                       kind=MovementKind.RECEIPT, user=self.user)

    def test_first_receipt_sets_cmup(self):
        self.receive(10, 100000)
        self.item.refresh_from_db()
        self.assertEqual(self.item.avg_cost, D("100000"))
        self.assertEqual(qty_on_hand(self.item), 10)

    def test_weighted_average(self):
        self.receive(10, 100000)
        self.receive(30, 120000)
        self.item.refresh_from_db()
        # (10*100000 + 30*120000) / 40 = 115000
        self.assertEqual(self.item.avg_cost, D("115000"))

    def test_cmup_uses_all_locations(self):
        self.receive(10, 100000, self.mag)
        self.receive(10, 200000, self.atl)
        self.item.refresh_from_db()
        self.assertEqual(self.item.avg_cost, D("150000"))

    def test_issue_valued_at_cmup_and_does_not_change_it(self):
        self.receive(10, 100000)
        self.receive(10, 120000)
        m = post_out(item=self.item, location=self.mag, quantity=5, kind=MovementKind.PROD_ISSUE, user=self.user)
        self.item.refresh_from_db()
        self.assertEqual(m.unit_cost, D("110000"))
        self.assertEqual(m.quantity, D("-5"))
        self.assertEqual(self.item.avg_cost, D("110000"))
        self.assertEqual(qty_on_hand(self.item), 15)

    def test_issue_more_than_stock_refused(self):
        self.receive(3, 1000)
        with self.assertRaises(StockError):
            post_out(item=self.item, location=self.mag, quantity=4, kind=MovementKind.SCRAP, user=self.user)
        self.assertEqual(qty_on_hand(self.item), 3)

    def test_stock_is_per_location(self):
        self.receive(5, 1000, self.mag)
        with self.assertRaises(StockError):
            post_out(item=self.item, location=self.atl, quantity=1, kind=MovementKind.SCRAP, user=self.user)

    def test_receipt_after_stock_out_resets_cmup(self):
        self.receive(5, 1000)
        post_out(item=self.item, location=self.mag, quantity=5, kind=MovementKind.SCRAP, user=self.user)
        self.receive(5, 3000)
        self.item.refresh_from_db()
        self.assertEqual(self.item.avg_cost, D("3000"))

    def test_transfer_keeps_total_and_cmup(self):
        self.receive(10, 1000)
        transfer(item=self.item, from_location=self.mag, to_location=self.atl, quantity=4, user=self.user)
        self.item.refresh_from_db()
        self.assertEqual(qty_on_hand(self.item, self.mag), 6)
        self.assertEqual(qty_on_hand(self.item, self.atl), 4)
        self.assertEqual(qty_on_hand(self.item), 10)
        self.assertEqual(self.item.avg_cost, D("1000"))

    def test_positive_adjustment_valued_at_cmup(self):
        self.receive(10, 1000)
        m = adjust(item=self.item, location=self.mag, difference=2, user=self.user)
        self.item.refresh_from_db()
        self.assertEqual(m.unit_cost, D("1000"))
        self.assertEqual(self.item.avg_cost, D("1000"))

    def test_inventory_posts_differences(self):
        self.receive(10, 1000)
        count = InventoryCount.objects.create(number="INV-1", location=self.mag, created_by=self.user)
        prepare_inventory(count)
        line = count.lines.get(item=self.item)
        self.assertEqual(line.expected_qty, 10)
        line.counted_qty = D("8")
        line.save()
        validate_inventory(count, self.user)
        self.assertEqual(qty_on_hand(self.item, self.mag), 8)
        count.refresh_from_db()
        self.assertEqual(count.status, InventoryCount.VALIDATED)
        with self.assertRaises(StockError):
            validate_inventory(count, self.user)

    def test_stock_card_running_balance(self):
        self.receive(10, 1000)
        post_out(item=self.item, location=self.mag, quantity=3, kind=MovementKind.PROD_ISSUE, user=self.user)
        self.receive(5, 1000)
        opening, rows = stock_card(self.item)
        self.assertEqual(opening, 0)
        self.assertEqual([r[1] for r in rows], [D("10"), D("7"), D("12")])
