"""
Loads fictitious demo data (items, suppliers, orders, receipts, pole models) so the
application can be shown to the client. All names and prices are invented examples.
Do NOT run on the client's real database.
"""
from datetime import timedelta
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from catalogue.models import BOMVersion, Category, Item, PaintCoat, PoleModel, PoleSection
from core.models import CompanySettings, DocumentSequence, UserProfile
from purchasing.models import PurchaseOrder, Supplier
from purchasing.services import create_receipt_from_order, validate_receipt
from stock.models import Location, MovementKind
from stock.services import post_in, post_out

# code, FR, EN, category, unit, min, reorder, opening qty, opening unit cost (FCFA)
ITEMS = [
    ("TUB-8M", "Fût conique importé 8 m", "Imported tapered shaft 8 m", "ACIER", "pc", 10, 20, 24, 185000),
    ("TUB-10M", "Fût conique importé 10 m", "Imported tapered shaft 10 m", "ACIER", "pc", 10, 20, 15, 238000),
    ("TUB-114", "Tube acier Ø114,3×4 — barre 6 m", "Steel tube Ø114.3×4 — 6 m bar", "ACIER", "pc", 10, 20, 30, 96000),
    ("TUB-89", "Tube acier Ø88,9×3,5 — barre 6 m", "Steel tube Ø88.9×3.5 — 6 m bar", "ACIER", "pc", 10, 20, 26, 64000),
    ("TUB-76", "Tube acier Ø76,1×3 — barre 6 m", "Steel tube Ø76.1×3 — 6 m bar", "ACIER", "pc", 10, 20, 22, 47000),
    ("PLT-400", "Platine de base 400x400", "Base plate 400x400", "ACIER", "pc", 20, 40, 60, 18500),
    ("CRS-SIMP", "Crosse simple 1,5 m", "Single bracket 1.5 m", "ACIER", "pc", 15, 30, 42, 22000),
    ("PAN-150", "Panneau mono 150 Wc", "Mono panel 150 Wp", "PAN", "pc", 15, 40, 30, 52000),
    ("PAN-200", "Panneau mono 200 Wc", "Mono panel 200 Wp", "PAN", "pc", 15, 40, 8, 68000),
    ("BAT-LFP-50", "Batterie LiFePO4 12,8 V 50 Ah", "LiFePO4 battery 12.8 V 50 Ah", "BAT", "pc", 15, 40, 22, 135000),
    ("BAT-LFP-100", "Batterie LiFePO4 12,8 V 100 Ah", "LiFePO4 battery 12.8 V 100 Ah", "BAT", "pc", 10, 30, 6, 248000),
    ("LED-30", "Tête LED 30 W", "LED head 30 W", "LED", "pc", 15, 40, 35, 38000),
    ("LED-60", "Tête LED 60 W", "LED head 60 W", "LED", "pc", 10, 30, 12, 61000),
    ("CTRL-MPPT-10", "Contrôleur MPPT 10 A", "MPPT controller 10 A", "CTRL", "pc", 20, 50, 40, 24000),
    ("CTRL-MPPT-20", "Contrôleur MPPT 20 A", "MPPT controller 20 A", "CTRL", "pc", 10, 30, 18, 39000),
    ("CAB-2X2.5", "Câble 2x2,5 mm²", "Cable 2x2.5 mm²", "CAB", "m", 200, 500, 850, 650),
    ("CAB-2X4", "Câble 2x4 mm²", "Cable 2x4 mm²", "CAB", "m", 150, 400, 120, 980),
    ("CON-MC4", "Connecteur MC4 (paire)", "MC4 connector (pair)", "CAB", "set", 50, 100, 140, 900),
    ("BOUL-M20", "Tige d'ancrage M20 + écrous", "M20 anchor bolt + nuts", "QUIN", "set", 40, 100, 160, 4200),
    ("BOUL-AV", "Boulonnerie antivol (kit)", "Anti-theft bolt kit", "QUIN", "set", 20, 50, 55, 3500),
    ("SUP-PAN", "Support panneau orientable", "Adjustable panel mount", "QUIN", "pc", 15, 40, 38, 15500),
    ("PEINT-ZINC", "Peinture riche en zinc", "Zinc-rich paint", "PEINT", "L", 20, 60, 45, 7800),
    ("PEINT-7016", "Peinture anthracite RAL 7016", "Anthracite paint RAL 7016", "PEINT", "L", 10, 30, 20, 9500),
    ("PEINT-6029", "Peinture vert menthe RAL 6029", "Mint green paint RAL 6029", "PEINT", "L", 10, 30, 18, 9800),
    ("PEINT-9016", "Peinture blanc RAL 9016", "White paint RAL 9016", "PEINT", "L", 10, 30, 18, 9200),
    ("ELEC-E6013", "Électrodes E6013 (kg)", "E6013 welding rods (kg)", "PEINT", "kg", 15, 40, 30, 2600),
]

BOMS = {
    "PL-8M-30W": ("Lampadaire solaire 8 m 30 W", "Solar street light 8 m 30 W", D("8"), 30, 150, 640, 2, [
        ("TUB-8M", 1), ("PLT-400", 1), ("CRS-SIMP", 1), ("PAN-150", 1), ("BAT-LFP-50", 1), ("LED-30", 1),
        ("CTRL-MPPT-10", 1), ("CAB-2X2.5", 12), ("CON-MC4", 1), ("BOUL-M20", 4),
        ("SUP-PAN", 1), ("ELEC-E6013", D("0.8")),
    ], (D("0.5"), D("1.5"), D("1"), D("1.5"), D("0.5"))),
    "PL-10M-60W": ("Lampadaire solaire 10 m 60 W", "Solar street light 10 m 60 W", D("10"), 60, 200, 1280, 3, [
        ("TUB-114", 1), ("TUB-89", D("0.417")), ("TUB-76", D("0.25")), ("PLT-400", 1), ("CRS-SIMP", 2),
        ("PAN-200", 1), ("BAT-LFP-100", 1), ("LED-60", 2), ("CTRL-MPPT-20", 1), ("CAB-2X4", 16), ("CON-MC4", 1),
        ("BOUL-M20", 4), ("BOUL-AV", 1), ("SUP-PAN", 1), ("ELEC-E6013", D("1.6")),
    ], (D("0.6"), D("2"), D("1.2"), D("1.8"), D("0.5"))),
}


class Command(BaseCommand):
    help = "Load fictitious demo data (empty database only)."

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="Run even if items already exist.")

    @transaction.atomic
    def handle(self, *args, **opts):
        if Item.objects.exists() and not opts["force"]:
            self.stdout.write("Demo data already present: nothing to load.")
            return
        call_command("init_app")
        User = get_user_model()
        admin, created = User.objects.get_or_create(username="admin", defaults={"is_staff": True, "is_superuser": True})
        if created:
            admin.set_password("admin123")
            admin.save()
        UserProfile.objects.update_or_create(user=admin, defaults={"role": UserProfile.ADMIN})
        op, created = User.objects.get_or_create(username="magasin", defaults={"first_name": "Magasinier"})
        if created:
            op.set_password("magasin123")
            op.save()

        cs = CompanySettings.get()
        if not cs.company_name:
            cs.company_name = "Société Démo Lampadaires Solaires"
            cs.address = "Zone industrielle\nDouala, Cameroun"
            cs.save()

        today = timezone.localdate()
        start = today - timedelta(days=375)
        mag = Location.objects.get(code="MAG")
        atl = Location.objects.get(code="ATL")
        cats = {c.code: c for c in Category.objects.all()}

        steel = Supplier.objects.create(name="Fournisseur Acier Démo", country="Cameroun", currency="XAF",
                                        payment_terms_days=30, lead_time_days=10, phone="+237 6xx xx xx xx")
        solar = Supplier.objects.create(name="Demo Solar Components Ltd", country="Chine", currency="USD",
                                        payment_terms_days=0, lead_time_days=60, email="sales@example.com")
        hardware = Supplier.objects.create(name="Quincaillerie Démo", country="Cameroun", currency="XAF",
                                           payment_terms_days=15, lead_time_days=3)
        supplier_for = {"ACIER": steel, "PAN": solar, "BAT": solar, "LED": solar, "CTRL": solar,
                        "CAB": hardware, "QUIN": hardware, "PEINT": hardware}

        items = {}
        for code, fr, en, cat, unit, mn, ro, q, cost in ITEMS:
            item = Item.objects.create(code=code, name_fr=fr, name_en=en, category=cats[cat], unit=unit,
                                       min_stock=mn, reorder_qty=ro, default_supplier=supplier_for[cat],
                                       default_location=mag, track_lots=cat in ("BAT", "PAN"))
            post_in(item=item, location=mag, quantity=q, kind=MovementKind.OPENING, unit_cost=cost,
                    user=admin, date=start, reference="OUVERTURE", note="Stock initial (démo)")
            items[code] = item

        tube_specs = {  # length, bottom Ø, top Ø, wall
            "TUB-8M": (8000, 150, 60, 3), "TUB-10M": (10000, 165, 65, 4),
            "TUB-114": (6000, 114.3, None, 4), "TUB-89": (6000, 88.9, None, 3.5), "TUB-76": (6000, 76.1, None, 3),
        }
        for code, (ln, d, dt, t) in tube_specs.items():
            Item.objects.filter(pk=items[code].pk).update(tube_length_mm=ln, tube_diameter_mm=d,
                                                          tube_top_diameter_mm=dt, tube_thickness_mm=t)

        # A received import order with landed costs (USD).
        po = PurchaseOrder.objects.create(
            number=DocumentSequence.next_number("BC", start), supplier=solar, date=start + timedelta(days=2),
            currency="USD", exchange_rate=D("605"), status=PurchaseOrder.SENT, created_by=admin,
            notes="Conteneur 20' — FOB Shenzhen",
        )
        po.lines.create(item=items["PAN-150"], quantity=40, unit_price=D("62"))
        po.lines.create(item=items["BAT-LFP-50"], quantity=40, unit_price=D("165"))
        po.lines.create(item=items["LED-30"], quantity=40, unit_price=D("48"))
        rec = create_receipt_from_order(po, admin, mag)
        rec.date = start + timedelta(days=30)
        rec.freight, rec.customs, rec.transit = D("1450000"), D("2380000"), D("420000")
        rec.supplier_delivery_ref = "BL-DEMO-001"
        rec.save()
        for line in rec.lines.all():
            line.lot = "LOT-DEMO-24A"
            line.save()
        validate_receipt(rec, admin)
        inv = solar.invoices.create(number="PI-DEMO-881", order=po, date=start + timedelta(days=2),
                                    due_date=start + timedelta(days=2), amount=round(po.total_xaf), created_by=admin)
        inv.payments.create(date=start + timedelta(days=3), amount=round(po.total_xaf), method="transfer",
                            reference="Virement", created_by=admin)
        steel.invoices.create(number="FA-2026-117", date=start + timedelta(days=5),
                              due_date=today - timedelta(days=5), amount=D("2850000"), created_by=admin)

        # A local order sent, waiting for delivery.
        po2 = PurchaseOrder.objects.create(
            number=DocumentSequence.next_number("BC", today), supplier=steel, date=today - timedelta(days=3),
            expected_date=today + timedelta(days=7), status=PurchaseOrder.SENT, created_by=admin,
        )
        po2.lines.create(item=items["TUB-10M"], quantity=20, unit_price=D("236000"))
        po2.lines.create(item=items["PLT-400"], quantity=40, unit_price=D("18000"))

        # A draft order.
        po3 = PurchaseOrder.objects.create(
            number=DocumentSequence.next_number("BC", today), supplier=hardware, date=today, created_by=admin,
        )
        po3.lines.create(item=items["CAB-2X4"], quantity=400, unit_price=D("950"))

        # Some workshop activity.
        for code, q in (("TUB-8M", 6), ("CAB-2X2.5", 72), ("BOUL-M20", 24)):
            post_out(item=items[code], location=mag, quantity=q, kind=MovementKind.TRANSFER_OUT, user=op,
                     date=today - timedelta(days=4), reference="TRF-ATL", note="Vers atelier")
            post_in(item=items[code], location=atl, quantity=q, kind=MovementKind.TRANSFER_IN, user=op,
                    date=today - timedelta(days=4), reference="TRF-ATL", note="Depuis magasin")
        post_out(item=items["PEINT-ZINC"], location=mag, quantity=2, kind=MovementKind.SCRAP, user=op,
                 date=today - timedelta(days=2), note="Pots endommagés")

        for code, (fr, en, h, led, wp, wh, nights, lines, hours) in BOMS.items():
            pm = PoleModel.objects.create(code=code, name_fr=fr, name_en=en, height_m=h, led_w=led, panel_wp=wp,
                                          battery_wh=wh, autonomy_nights=nights)
            bom = BOMVersion.objects.create(pole_model=pm, version_no=1, valid_from=start,
                                            hours_cutting=hours[0], hours_welding=hours[1],
                                            hours_finishing=hours[2], hours_assembly=hours[3],
                                            hours_testing=hours[4])
            for icode, q in lines:
                bom.lines.create(item=items[icode], quantity=q)

        # Designs: an imported conical pole (one colour) and a locally built two-colour pole.
        pm8 = PoleModel.objects.get(code="PL-8M-30W")
        PoleModel.objects.filter(pk=pm8.pk).update(construction=PoleModel.IMPORTED, bracket_length_mm=1500)
        PoleSection.objects.create(pole_model=pm8, position=1, shape=PoleSection.CONICAL, item=items["TUB-8M"],
                                   length_mm=8000, bottom_diameter_mm=150, top_diameter_mm=60, thickness_mm=3)
        PaintCoat.objects.create(pole_model=pm8, position=1, color_hex="#293133", ral_code="7016",
                                 color_name="Gris anthracite", finish="satin", item=items["PEINT-7016"])

        pm10 = PoleModel.objects.get(code="PL-10M-60W")
        PoleModel.objects.filter(pk=pm10.pk).update(construction=PoleModel.LOCAL, bracket_count=2, bracket_length_mm=1200)
        for pos, (code, ln, d, t, joint, coat) in enumerate([
            ("TUB-114", 6000, D("114.3"), 4, "welded", 1), ("TUB-89", 2500, D("88.9"), D("3.5"), "sleeve", 2),
            ("TUB-76", 1500, D("76.1"), 3, "sleeve", 2)], start=1):
            PoleSection.objects.create(pole_model=pm10, position=pos, shape=PoleSection.STRAIGHT, item=items[code],
                                       length_mm=ln, bottom_diameter_mm=d, top_diameter_mm=d, thickness_mm=t,
                                       joint=joint, visible_coat=coat)
        PaintCoat.objects.create(pole_model=pm10, position=1, color_hex="#20603D", ral_code="6029",
                                 color_name="Vert menthe", finish="gloss", item=items["PEINT-6029"])
        PaintCoat.objects.create(pole_model=pm10, position=2, color_hex="#F6F6F6", ral_code="9016",
                                 color_name="Blanc signalisation", finish="gloss", item=items["PEINT-9016"])
        for pm in (pm8, pm10):
            pm.refresh_from_db()
            PoleModel.objects.filter(pk=pm.pk).update(height_m=D(pm.design_height_mm) / 1000)

        self._history(admin, op, items, today, mag, [pm8, pm10], {"solar": solar, "steel": steel, "hardware": hardware})
        self._sales(admin, op, items, today, mag, [pm8, pm10])
        from lamps.services import load_catalogue
        load_catalogue()  # RoadSmart lamp pages (photos are fetched from the lamp page by an administrator)

        self.stdout.write(self.style.SUCCESS(
            "Demo data loaded. Log in with admin / admin123 (administrator) or magasin / magasin123 (operator)."))


    # ------------------------------------------------------------------
    def _history(self, admin, op, items, today, mag, models, suppliers):
        """Twelve months of purchases and production so that analytics have something to show."""
        import random

        from production import services as prod
        from stock.services import qty_on_hand

        rng = random.Random(42)
        pf = Location.objects.get(code="PF")
        supplier_of = {it.pk: it.default_supplier for it in items.values()}
        for k in range(11, -1, -1):
            d0 = today - timedelta(days=30 * k + 22)
            drift = D("1") + D("0.012") * (11 - k)          # prices creep up over the year
            plan = {models[0]: 3 + (k % 3) + (2 if k in (3, 4, 5) else 0), models[1]: 2 + (k % 2) + (1 if k < 4 else 0)}

            # What this month's production needs, materials + paint
            need = {}
            for pm, q in plan.items():
                for line in pm.current_bom.lines.select_related("item"):
                    need[line.item] = need.get(line.item, D("0")) + line.quantity * q
                for p in pm.paint_plan():
                    if p["item"]:
                        need[p["item"]] = need.get(p["item"], D("0")) + p["litres"] * q * D("1.15")
            orders = {}
            for item, q in need.items():
                missing = q + item.min_stock - qty_on_hand(item, mag)
                if missing > 0:
                    qty = max(missing, item.reorder_qty).quantize(D("1"))
                    orders.setdefault(supplier_of[item.pk], []).append((item, qty))
            for sup, lines in orders.items():
                usd = sup.currency == "USD"
                po = PurchaseOrder.objects.create(
                    number=DocumentSequence.next_number("BC", d0), supplier=sup, date=d0 - timedelta(days=12 if not usd else 50),
                    currency=sup.currency, exchange_rate=D("605") if usd else D("1"), status=PurchaseOrder.SENT, created_by=admin)
                for item, qty in lines:
                    base = item.avg_cost / (D("605") * D("1.35")) if usd else item.avg_cost
                    price = (base * drift * D(str(rng.uniform(0.97, 1.03)))).quantize(D("0.01") if usd else D("1"))
                    po.lines.create(item=item, quantity=qty, unit_price=max(price, D("0.01")))
                rec = create_receipt_from_order(po, admin, mag)
                rec.date = d0
                goods = po.total_xaf
                if usd:
                    rec.freight, rec.customs, rec.transit = (goods * D("0.12")).quantize(D("1")), (goods * D("0.18")).quantize(D("1")), D("350000")
                else:
                    rec.transit = D("25000")
                rec.save()
                validate_receipt(rec, admin)
                amount = round(po.total_xaf + rec.landed_costs_total)
                inv = sup.invoices.create(number=f"F-{po.number}", order=po, date=d0, amount=amount,
                                          due_date=d0 + timedelta(days=sup.payment_terms_days), created_by=admin)
                pay_day = d0 + timedelta(days=max(sup.payment_terms_days, 5))
                if pay_day <= today - timedelta(days=3):
                    inv.payments.create(date=pay_day, amount=amount, method="transfer", reference="Virement", created_by=admin)

            for pm, q in plan.items():
                start_day, end_day = d0 + timedelta(days=3), d0 + timedelta(days=10 + rng.randint(0, 4))
                o = prod.create_order(pole_model=pm, quantity=q, user=admin, source_location=mag, output_location=pf,
                                      planned_start=start_day, planned_end=end_day)
                prod.release(o)
                prod.start(o, op, date=start_day)
                if k == 0 and pm == models[1]:
                    continue  # leave one order in progress
                hours = {l.pk: (l.planned_hours * D(str(rng.uniform(0.9, 1.25)))).quantize(D("0.25")) for l in o.labour.all()}
                paint = {p.pk: (p.planned_litres * D(str(rng.uniform(1.0, 1.15)))).quantize(D("0.01")) for p in o.paints.all()}
                prod.complete(o, op, qty_produced=q, actual_hours=hours, paint_litres=paint, date=end_day,
                              failed_qc=1 if rng.random() < 0.15 else 0)
        # A draft and a released order for the coming days
        for pm, q, rel in ((models[0], 6, True), (models[1], 4, False)):
            o = prod.create_order(pole_model=pm, quantity=q, user=admin, source_location=mag, output_location=pf,
                                  planned_start=today + timedelta(days=2))
            if rel:
                prod.release(o)

    # ------------------------------------------------------------------
    def _sales(self, admin, op, items, today, mag, models):
        """A few fictitious customers, orders, deliveries and payments."""
        from production.models import FinishedPole
        from sales import services as sal
        from sales.models import Customer, CustomerPayment, SalesOrder

        c1 = Customer.objects.create(name="Commune Démo de Bonabéri", city="Douala", contact_name="Service technique",
                                     phone="+237 600 00 00 01")
        c2 = Customer.objects.create(name="Entreprise BTP Démo", city="Yaoundé", phone="+237 600 00 00 02")
        c3 = Customer.objects.create(name="Client particulier Démo", city="Kribi")
        pm8, pm10 = models
        lamp = items["LED-30"]

        def order(customer, lines, days_ago, expected_in=7):
            so = SalesOrder.objects.create(
                number=DocumentSequence.next_number("CV", today - timedelta(days=days_ago)), customer=customer,
                date=today - timedelta(days=days_ago), expected_date=today + timedelta(days=expected_in - days_ago),
                created_by=admin)
            for pm, item, q, price in lines:
                so.lines.create(pole_model=pm, item=item, quantity=q, unit_price=price)
            sal.confirm(so)
            so.refresh_from_db()
            return so

        def in_stock(pm):
            return FinishedPole.objects.filter(pole_model=pm, status="in_stock", qc_passed=True).count()

        # Fully delivered and paid
        so = order(c1, [(pm8, None, min(4, in_stock(pm8)), 650000), (None, lamp, 4, 55000)], 40)
        d = sal.create_delivery(so, op, mag)
        d.date, d.received_by, d.vehicle = today - timedelta(days=33), "M. Ekwalla", "Camion LT-123-AB"
        d.save()
        sal.validate_delivery(d, op)
        CustomerPayment.objects.create(order=so, date=today - timedelta(days=30), amount=so.total, method="transfer",
                                       reference="Virement mairie", created_by=admin)
        # Partly delivered, deposit received
        so = order(c2, [(pm10, None, min(3, in_stock(pm10)) + 1, 1150000)], 12)
        d = sal.create_delivery(so, op, mag)
        line = d.lines.get()
        keep = list(line.poles.all())[:max(1, int(line.quantity) - 1)]
        line.poles.set(keep)
        line.quantity = len(keep)
        line.save()
        d.date = today - timedelta(days=5)
        d.save()
        sal.validate_delivery(d, op)
        CustomerPayment.objects.create(order=so, date=today - timedelta(days=12), amount=so.total // 2,
                                       method="cheque", reference="Acompte 50 %", created_by=admin)
        # Confirmed, waiting for delivery
        order(c3, [(pm8, None, 1, 690000), (None, lamp, 1, 58000)], 2)
