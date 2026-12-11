from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.test import TestCase

from catalogue.models import BOMVersion, Category, Item, PaintCoat, PoleModel, PoleSection
from stock.models import Location, MovementKind
from stock.services import StockError, post_in, qty_on_hand

from .models import CostSettings, FinishedPole, ProductionOrder
from .services import cancel, complete, create_order, issue_extra, release, return_material, shortages, standard_cost, start


class ProductionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("op", password="x")
        cat = Category.objects.create(code="X", name_fr="X")
        self.tube = Item.objects.create(code="TUB", name_fr="Tube", category=cat)
        self.led = Item.objects.create(code="LED", name_fr="LED", category=cat)
        self.paint = Item.objects.create(code="PNT", name_fr="Peinture", category=cat, unit="L")
        self.mag = Location.objects.create(code="MAG", name="Magasin")
        self.pf = Location.objects.create(code="PF", name="Produits finis", kind=Location.FINISHED)
        for item, q, c in ((self.tube, 10, 100000), (self.led, 10, 40000), (self.paint, 20, 8000)):
            post_in(item=item, location=self.mag, quantity=q, unit_cost=c, kind=MovementKind.OPENING, user=self.user)
        self.pm = PoleModel.objects.create(code="PL8", name_fr="Poteau 8 m")
        bom = BOMVersion.objects.create(pole_model=self.pm, version_no=1, hours_welding=D("2"), hours_assembly=D("1"))
        bom.lines.create(item=self.tube, quantity=1)
        bom.lines.create(item=self.led, quantity=1)
        # 8 m straight tube, Ø100 mm -> 2.51 m² ; coverage 8 m²/L -> 0.314 L per pole
        PoleSection.objects.create(pole_model=self.pm, position=1, length_mm=8000, bottom_diameter_mm=100,
                                   top_diameter_mm=100, thickness_mm=3)
        PaintCoat.objects.create(pole_model=self.pm, position=1, color_hex="#293133", ral_code="7016",
                                 item=self.paint, coverage_m2_per_l=8)
        cs = CostSettings.get()
        cs.rate_welding, cs.rate_assembly, cs.overhead_mode, cs.overhead_value = 3000, 2000, "percent", 10
        cs.save()

    def order(self, qty=4):
        return create_order(pole_model=self.pm, quantity=qty, user=self.user, source_location=self.mag,
                            output_location=self.pf)

    def test_standard_cost(self):
        sc = standard_cost(self.pm)
        self.assertEqual(sc["materials"], D("140000"))
        self.assertEqual(sc["paint"], D("2512"))      # 2.51 m² / 8 m²/L = 0.314 L x 8000
        self.assertEqual(sc["labour"], D("8000"))     # 2 h x 3000 + 1 h x 2000
        self.assertEqual(sc["overhead"], D("15051"))  # 10 % of 150 512
        self.assertEqual(sc["total"], sc["materials"] + sc["paint"] + sc["labour"] + sc["overhead"])

    def test_full_cycle_with_paint_per_pole(self):
        o = self.order(4)
        self.assertEqual(o.paints.get().planned_litres, D("1.256"))
        self.assertEqual(release(o), [])
        start(o, self.user)
        self.assertEqual(qty_on_hand(self.tube), 6)
        o.refresh_from_db()
        lab = {l.pk: (D("9") if l.workstation == "welding" else l.planned_hours) for l in o.labour.all()}
        paint_line = o.paints.get()
        complete(o, self.user, qty_produced=4, actual_hours=lab, paint_litres={paint_line.pk: D("1.2")})
        o.refresh_from_db()
        self.assertEqual(o.status, ProductionOrder.COMPLETED)
        self.assertEqual(o.cost_materials, D("560000"))
        self.assertEqual(o.cost_paint, D("9600"))           # 1.2 L x 8000
        self.assertEqual(o.cost_labour, D("35000"))         # 9 h x 3000 + 4 h x 2000
        self.assertEqual(o.cost_overhead, D("60460"))       # 10 % of 604 600
        self.assertEqual(o.unit_cost, D("166265"))          # 665 060 / 4
        self.assertEqual(qty_on_hand(self.paint), D("18.8"))
        poles = list(FinishedPole.objects.filter(order=o))
        self.assertEqual(len(poles), 4)
        self.assertTrue(all(p.unit_cost == D("166265") for p in poles))
        usage = poles[0].paint_usage.get()
        self.assertEqual(usage.litres, D("0.300"))           # 1.2 L shared by 4 poles
        self.assertEqual(usage.color_hex, "#293133")
        self.assertEqual(poles[0].paint_litres, D("0.300"))
        self.assertTrue(poles[0].serial_no.startswith("PL8-"))

    def test_shortage_blocks_start(self):
        o = self.order(12)
        short = release(o)
        self.assertEqual({s["item"].code for s in short}, {"TUB", "LED"})
        with self.assertRaises(StockError):
            start(o, self.user)
        self.assertEqual(qty_on_hand(self.tube), 10)  # nothing issued

    def test_extra_issue_and_return(self):
        o = self.order(2)
        release(o)
        start(o, self.user)
        issue_extra(o, self.led, 1, self.user)
        m = o.materials.get(item=self.tube)
        return_material(o, m, 1, self.user)
        self.assertEqual(qty_on_hand(self.tube), 9)
        self.assertEqual(qty_on_hand(self.led), 7)
        o.refresh_from_db()
        self.assertEqual(o.issued_value, D("220000"))  # 1 tube + 3 LED

    def test_cancel_rules(self):
        o = self.order(1)
        release(o)
        cancel(o)
        self.assertEqual(o.status, ProductionOrder.CANCELLED)
        o2 = self.order(1)
        release(o2)
        start(o2, self.user)
        with self.assertRaises(StockError):
            cancel(o2)

    def test_two_tone_paint_plan(self):
        PaintCoat.objects.create(pole_model=self.pm, position=2, color_hex="#FFFFFF", coverage_m2_per_l=8)
        s = self.pm.sections.get()
        s.visible_coat = 1
        s.save()
        plan = {p["coat"]: p["litres"] for p in self.pm.paint_plan()}
        self.assertGreater(plan[1], 0)
        self.assertEqual(plan[2], 0)


class FailedQualityStockTests(ProductionTests):
    def test_failed_poles_not_counted_as_ready_to_sell(self):
        o = self.order(4)
        release(o)
        start(o, self.user)
        o.refresh_from_db()
        complete(o, self.user, qty_produced=4, actual_hours={l.pk: l.planned_hours for l in o.labour.all()},
                 paint_litres={p.pk: p.planned_litres for p in o.paints.all()}, failed_qc=1)
        self.assertEqual(FinishedPole.objects.filter(qc_passed=False).count(), 1)
        self.client.force_login(self.user)
        r = self.client.get("/production/poles/")
        row = r.context["summary"][0]
        self.assertEqual(row["n"], 3)
        self.assertEqual(row["failed"], 1)
        # The red "failed the quality check" line (checked without depending on the language).
        self.assertContains(r, '<i class="bi bi-x-circle-fill"></i> 1 ')
