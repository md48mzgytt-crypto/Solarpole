from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from catalogue.models import BOMVersion, Category, Item, PoleModel
from core.models import UserProfile
from production.models import FinishedPole
from production.services import complete, create_order, release, start
from stock.models import Location, MovementKind, StockMovement
from stock.services import StockError, post_in, qty_on_hand

from . import services
from .models import Customer, CustomerPayment, Delivery, SalesOrder


class SalesTestBase(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("op", password="x")
        cat = Category.objects.create(code="X", name_fr="X")
        self.tube = Item.objects.create(code="TUB", name_fr="Tube", category=cat)
        self.lamp = Item.objects.create(code="LED-30", name_fr="Tête LED 30 W", category=cat)
        self.mag = Location.objects.create(code="MAG", name="Magasin")
        self.pf = Location.objects.create(code="PF", name="Produits finis", kind=Location.FINISHED)
        post_in(item=self.tube, location=self.mag, quantity=10, unit_cost=100000, kind=MovementKind.OPENING,
                user=self.user)
        post_in(item=self.lamp, location=self.mag, quantity=20, unit_cost=40000, kind=MovementKind.OPENING,
                user=self.user)
        self.pm = PoleModel.objects.create(code="PL8", name_fr="Poteau 8 m")
        bom = BOMVersion.objects.create(pole_model=self.pm, version_no=1)
        bom.lines.create(item=self.tube, quantity=1)
        o = create_order(pole_model=self.pm, quantity=3, user=self.user, source_location=self.mag,
                         output_location=self.pf)
        release(o)
        start(o, self.user)
        complete(o, self.user, qty_produced=3, actual_hours={}, paint_litres={}, failed_qc=1)
        self.poles = list(FinishedPole.objects.order_by("serial_no"))  # first pole failed the quality check
        self.customer = Customer.objects.create(name="Commune de Douala 5e")

    def make_order(self, poles=2, lamps=5, confirm=True):
        so = SalesOrder.objects.create(number=f"CV-T-{SalesOrder.objects.count() + 1}", customer=self.customer,
                                       created_by=self.user)
        if poles:
            so.lines.create(pole_model=self.pm, quantity=poles, unit_price=450000)
        if lamps:
            so.lines.create(item=self.lamp, quantity=lamps, unit_price=60000)
        if confirm:
            services.confirm(so)
            so.refresh_from_db()
        return so


class SalesServiceTests(SalesTestBase):
    def test_full_delivery_updates_stock_poles_and_margin(self):
        so = self.make_order(poles=2, lamps=5)
        d = services.create_delivery(so, self.user, self.mag)
        pole_line = d.lines.get(so_line__pole_model=self.pm)
        # Only quality-checked poles are pre-selected
        self.assertEqual(pole_line.quantity, 2)
        self.assertNotIn(self.poles[0], pole_line.poles.all())
        services.validate_delivery(d, self.user)

        so.refresh_from_db()
        self.assertEqual(so.status, SalesOrder.DELIVERED)
        self.assertEqual(qty_on_hand(self.lamp), 15)
        mv = StockMovement.objects.get(kind=MovementKind.DELIVERY)
        self.assertEqual(mv.quantity, -5)
        self.assertEqual(mv.unit_cost, D("40000"))
        self.assertEqual(FinishedPole.objects.filter(status=FinishedPole.DELIVERED).count(), 2)
        pole_cost = sum(p.unit_cost for p in self.poles[1:])
        self.assertEqual(so.delivered_value, 2 * 450000 + 5 * 60000)
        self.assertEqual(so.delivered_cost, pole_cost + 5 * 40000)
        self.assertEqual(so.margin, so.delivered_value - so.delivered_cost)

    def test_partial_delivery_then_close(self):
        so = self.make_order(poles=2, lamps=5)
        d = services.create_delivery(so, self.user, self.mag)
        pole_line = d.lines.get(so_line__pole_model=self.pm)
        pole_line.poles.set([self.poles[1]])
        pole_line.quantity = 1
        pole_line.save()
        lamp_line = d.lines.get(so_line__item=self.lamp)
        lamp_line.quantity = 2
        lamp_line.save()
        services.validate_delivery(d, self.user)
        so.refresh_from_db()
        self.assertEqual(so.status, SalesOrder.PARTIAL)
        self.assertEqual(so.lines.get(item=self.lamp).remaining_qty, 3)
        # Second delivery proposes only what is left
        d2 = services.create_delivery(so, self.user, self.mag)
        self.assertEqual(d2.lines.get(so_line__item=self.lamp).quantity, 3)
        self.assertEqual(list(d2.lines.get(so_line__pole_model=self.pm).poles.all()), [self.poles[2]])
        services.cancel_delivery(d2)
        services.close(so)
        so.refresh_from_db()
        self.assertEqual(so.status, SalesOrder.CLOSED)
        with self.assertRaises(StockError):
            services.create_delivery(so, self.user, self.mag)

    def test_cannot_deliver_more_than_ordered(self):
        so = self.make_order(poles=0, lamps=5)
        d = services.create_delivery(so, self.user, self.mag)
        line = d.lines.get()
        line.quantity = 6
        line.save()
        with self.assertRaises(StockError):
            services.validate_delivery(d, self.user)
        self.assertEqual(qty_on_hand(self.lamp), 20)

    def test_cannot_deliver_more_lamps_than_in_stock(self):
        so = self.make_order(poles=0, lamps=25)
        d = services.create_delivery(so, self.user, self.mag)
        with self.assertRaises(StockError):
            services.validate_delivery(d, self.user)
        self.assertEqual(qty_on_hand(self.lamp), 20)
        self.assertEqual(Delivery.objects.get(pk=d.pk).status, Delivery.DRAFT)

    def test_failed_qc_pole_refused(self):
        so = self.make_order(poles=1, lamps=0)
        d = services.create_delivery(so, self.user, self.mag)
        line = d.lines.get()
        line.poles.set([self.poles[0]])
        line.quantity = 1
        line.save()
        with self.assertRaises(StockError):
            services.validate_delivery(d, self.user)
        self.assertEqual(FinishedPole.objects.get(pk=self.poles[0].pk).status, FinishedPole.IN_STOCK)

    def test_pole_cannot_be_delivered_twice(self):
        so1 = self.make_order(poles=1, lamps=0)
        so2 = self.make_order(poles=1, lamps=0)
        d1 = services.create_delivery(so1, self.user, self.mag)
        d2 = services.create_delivery(so2, self.user, self.mag)
        # Poles on another open delivery note are not offered again
        self.assertNotEqual(set(d1.lines.get().poles.all()), set(d2.lines.get().poles.all()))
        line2 = d2.lines.get()
        line2.poles.set(d1.lines.get().poles.all())
        line2.save()
        services.validate_delivery(d1, self.user)
        with self.assertRaises(StockError):
            services.validate_delivery(d2, self.user)

    def test_serial_count_must_match_quantity(self):
        so = self.make_order(poles=2, lamps=0)
        d = services.create_delivery(so, self.user, self.mag)
        line = d.lines.get()
        line.poles.set([self.poles[1]])  # quantity still 2
        with self.assertRaises(StockError):
            services.validate_delivery(d, self.user)

    def test_draft_order_cannot_be_delivered_and_delivered_order_cannot_be_cancelled(self):
        so = self.make_order(poles=0, lamps=1, confirm=False)
        with self.assertRaises(StockError):
            services.create_delivery(so, self.user, self.mag)
        services.confirm(so)
        so.refresh_from_db()
        services.validate_delivery(services.create_delivery(so, self.user, self.mag), self.user)
        with self.assertRaises(StockError):
            services.cancel(so)

    def test_only_one_draft_delivery_per_order(self):
        so = self.make_order()
        services.create_delivery(so, self.user, self.mag)
        with self.assertRaises(StockError):
            services.create_delivery(so, self.user, self.mag)

    def test_balance_with_deposit(self):
        so = self.make_order(poles=0, lamps=5)  # 300 000
        CustomerPayment.objects.create(order=so, amount=100000, created_by=self.user)
        self.assertEqual(so.balance, 200000)
        self.assertEqual(self.customer.balance_due, -100000)  # deposit, nothing delivered yet
        services.validate_delivery(services.create_delivery(so, self.user, self.mag), self.user)
        self.assertEqual(self.customer.balance_due, 200000)


class SalesViewTests(SalesTestBase):
    def setUp(self):
        super().setUp()
        self.client.login(username="op", password="x")

    def test_create_order_and_deliver_through_screens(self):
        r = self.client.post(reverse("sale_new"), {
            "customer_name": self.customer.name, "date": "2026-12-09",
            "lines-TOTAL_FORMS": "2", "lines-INITIAL_FORMS": "0", "lines-MIN_NUM_FORMS": "1", "lines-MAX_NUM_FORMS": "1000",
            "lines-0-pole_model": f"{self.pm.code} — {self.pm.name}", "lines-0-quantity": "1", "lines-0-unit_price": "450000",
            "lines-1-item": self.lamp.code, "lines-1-quantity": "2", "lines-1-unit_price": "60000",
        })
        so = SalesOrder.objects.get()
        self.assertRedirects(r, reverse("sale_detail", args=[so.pk]))
        self.assertTrue(so.number.startswith("CV-"))
        self.assertEqual(so.total, 570000)
        self.client.post(reverse("sale_action", args=[so.pk, "confirm"]))
        r = self.client.post(reverse("sale_action", args=[so.pk, "deliver"]), {"location": self.mag.pk})
        d = Delivery.objects.get()
        self.assertTrue(d.number.startswith("BL-"))
        pole_line = d.lines.get(so_line__pole_model=self.pm)
        lamp_line = d.lines.get(so_line__item=self.lamp)
        self.assertEqual(self.client.get(reverse("delivery_detail", args=[d.pk])).status_code, 200)
        self.client.post(reverse("delivery_detail", args=[d.pk]), {
            "date": "2026-12-10", "location": self.mag.pk, "validate": "1",
            f"poles_{pole_line.pk}": str(self.poles[2].pk), f"qty_{lamp_line.pk}": "2",
        })
        d.refresh_from_db()
        self.assertEqual(d.status, Delivery.VALIDATED)
        self.assertEqual(FinishedPole.objects.get(pk=self.poles[2].pk).status, FinishedPole.DELIVERED)
        for name in ("sale_print", "sale_detail"):
            self.assertEqual(self.client.get(reverse(name, args=[so.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("delivery_print", args=[d.pk])).status_code, 200)
        self.assertContains(self.client.get(reverse("pole_detail", args=[self.poles[2].pk])), self.customer.name)
        self.assertContains(self.client.get(reverse("customer_detail", args=[self.customer.pk])), self.poles[2].serial_no)

    def test_failed_qc_pole_cannot_be_posted_from_screen(self):
        so = self.make_order(poles=1, lamps=0)
        d = services.create_delivery(so, self.user, self.mag)
        line = d.lines.get()
        self.client.post(reverse("delivery_detail", args=[d.pk]), {
            "date": "2026-12-10", "location": self.mag.pk, "validate": "1", f"poles_{line.pk}": str(self.poles[0].pk),
        })
        self.assertEqual(FinishedPole.objects.get(pk=self.poles[0].pk).status, FinishedPole.IN_STOCK)
        self.assertEqual(Delivery.objects.get(pk=d.pk).status, Delivery.DRAFT)

    def test_payment_and_operator_cannot_cancel(self):
        UserProfile.objects.update_or_create(user=self.user, defaults={"role": UserProfile.OPERATOR})
        so = self.make_order(poles=0, lamps=1)
        self.client.post(reverse("sale_action", args=[so.pk, "payment"]),
                         {"date": "2026-12-09", "amount": "20000", "method": "mobile"})
        self.assertEqual(so.paid, 20000)
        self.client.post(reverse("sale_action", args=[so.pk, "cancel"]))
        so.refresh_from_db()
        self.assertEqual(so.status, SalesOrder.CONFIRMED)

    def test_cancel_delivery_keeps_record(self):
        so = self.make_order(poles=0, lamps=1)
        d = services.create_delivery(so, self.user, self.mag)
        self.client.post(reverse("delivery_detail", args=[d.pk]), {"date": "2026-12-10", "location": self.mag.pk,
                                                                    "cancel": "1"})
        self.assertEqual(Delivery.objects.get(pk=d.pk).status, Delivery.CANCELLED)

    def test_lists_and_dashboard(self):
        self.make_order()
        for name in ("sale_list", "customer_list", "delivery_list", "dashboard", "sale_new", "customer_new"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_line_needs_exactly_one_product(self):
        r = self.client.post(reverse("sale_new"), {
            "customer_name": self.customer.name, "date": "2026-12-09",
            "lines-TOTAL_FORMS": "1", "lines-INITIAL_FORMS": "0", "lines-MIN_NUM_FORMS": "1", "lines-MAX_NUM_FORMS": "1000",
            "lines-0-pole_model": self.pm.code, "lines-0-item": self.lamp.code, "lines-0-quantity": "1", "lines-0-unit_price": "1",
        })
        self.assertEqual(r.status_code, 200)
        self.assertFalse(SalesOrder.objects.exists())


class EmptyListsTests(TestCase):
    """On a new install the order form explains why the lists are empty and how to fill them."""

    def setUp(self):
        self.user = get_user_model().objects.create_user("op", password="x")
        self.client.force_login(self.user)

    def test_hints_when_nothing_exists(self):
        r = self.client.get("/sales/new/")
        self.assertContains(r, 'list="customer-list"')
        # The RoadSmart lamps are loaded and offered as items even on a new install.
        self.assertFalse(r.context["no_items"])
        self.assertContains(r, '<option value="ST2-60 — ')

    def test_customer_created_from_customer_page_comes_back_selected(self):
        r = self.client.post("/sales/customers/new/?for=sale", {"name": "Mairie de Douala", "is_active": "on"})
        c = Customer.objects.get(name="Mairie de Douala")
        self.assertRedirects(r, f"/sales/new/?customer={c.pk}", fetch_redirect_response=False)
        r = self.client.get(f"/sales/new/?customer={c.pk}")
        self.assertEqual(r.context["form"]["customer_name"].value(), "Mairie de Douala")


class TypedCustomerTests(SalesTestBase):
    """The customer is typed by name on the order: existing ones are reused, new ones are created."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def post_order(self, **fields):
        data = {"date": "2026-12-11", "lines-TOTAL_FORMS": "1", "lines-INITIAL_FORMS": "0",
                "lines-MIN_NUM_FORMS": "1", "lines-MAX_NUM_FORMS": "1000",
                "lines-0-item": self.lamp.code, "lines-0-quantity": "1", "lines-0-unit_price": "60000"}
        data.update(fields)
        return self.client.post(reverse("sale_new"), data)

    def test_new_name_creates_customer_with_address_and_phone(self):
        self.post_order(customer_name="  Hôpital  Laquintinie ", customer_phone="699 00 00 00",
                        delivery_address="Akwa, Douala")
        c = Customer.objects.get(name="Hôpital Laquintinie")
        self.assertEqual(c.address, "Akwa, Douala")
        self.assertEqual(c.phone, "699 00 00 00")
        self.assertEqual(SalesOrder.objects.get().customer, c)

    def test_existing_name_any_case_reuses_customer(self):
        self.customer.address = "Bonabéri"
        self.customer.save()
        self.post_order(customer_name=self.customer.name.upper(), delivery_address="Chantier Ndokoti")
        self.assertEqual(Customer.objects.count(), 1)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.address, "Bonabéri")  # existing address never overwritten
        so = SalesOrder.objects.get()
        self.assertEqual(so.customer, self.customer)
        self.assertEqual(so.delivery_address, "Chantier Ndokoti")

    def test_name_required(self):
        r = self.post_order(customer_name="   ")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(SalesOrder.objects.exists())

    def test_existing_customers_suggested(self):
        r = self.client.get(reverse("sale_new"))
        self.assertContains(r, f'<option value="{self.customer.name}"')


class TypedProductTests(SalesTestBase):
    """Pole models and items are typed on each line, with suggestions."""

    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)

    def post(self, **line):
        data = {"customer_name": "Client", "date": "2026-12-11", "lines-TOTAL_FORMS": "2", "lines-INITIAL_FORMS": "0",
                "lines-MIN_NUM_FORMS": "1", "lines-MAX_NUM_FORMS": "1000"}
        data.update(line)
        return self.client.post(reverse("sale_new"), data)

    def test_pole_found_by_code_or_name_any_case(self):
        self.post(**{"lines-0-pole_model": self.pm.name_fr.upper(), "lines-0-quantity": "2",
                     "lines-0-unit_price": "500000"})
        self.assertEqual(SalesOrder.objects.get().lines.get().pole_model, self.pm)

    def test_new_pole_model_created_once(self):
        n = PoleModel.objects.count()
        self.post(**{"lines-0-pole_model": "Poteau conique 10 m", "lines-0-quantity": "1", "lines-0-unit_price": "1",
                     "lines-1-pole_model": "poteau conique 10 m", "lines-1-quantity": "1", "lines-1-unit_price": "1"})
        self.assertEqual(PoleModel.objects.count(), n + 1)
        pm = PoleModel.objects.get(name_fr="Poteau conique 10 m")
        self.assertEqual(pm.code, "POTEAU-CONIQUE-10-M")
        self.assertEqual(SalesOrder.objects.get().lines.filter(pole_model=pm).count(), 2)

    def test_unknown_item_refused_and_nothing_created(self):
        self.client.get(reverse("sale_new"))  # loads the lamp catalogue first
        n = Item.objects.count()
        r = self.post(**{"lines-0-item": "Lampe inconnue", "lines-0-quantity": "1", "lines-0-unit_price": "1"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(SalesOrder.objects.exists())
        self.assertEqual(Item.objects.count(), n)

    def test_roadsmart_lamp_can_be_sold(self):
        self.client.get(reverse("sale_new"))  # loads the catalogue and its items
        self.post(**{"lines-0-item": "ST2-120 — anything", "lines-0-quantity": "3", "lines-0-unit_price": "300000"})
        line = SalesOrder.objects.get().lines.get()
        self.assertEqual(line.item.code, "ST2-120")

    def test_edit_shows_typed_values(self):
        so = self.make_order(confirm=False)
        r = self.client.get(reverse("sale_edit", args=[so.pk]))
        self.assertContains(r, f'value="{self.pm.code} — ')
        self.assertContains(r, f'value="{self.lamp.code} — ')
