"""First-time setup: default locations and categories. Safe to run several times."""
from django.core.management.base import BaseCommand

from catalogue.models import Category
from core.models import CompanySettings
from stock.models import Location

LOCATIONS = [
    ("MAG", "Magasin matières", Location.RAW),
    ("ATL", "Atelier", Location.RAW),
    ("PF", "Produits finis", Location.FINISHED),
    ("REB", "Rebut", Location.SCRAP),
]
CATEGORIES = [
    ("ACIER", "Acier et structure", "Steel and structure"),
    ("PAN", "Panneaux solaires", "Solar panels"),
    ("BAT", "Batteries", "Batteries"),
    ("LED", "Luminaires LED", "LED luminaires"),
    ("CTRL", "Contrôleurs", "Controllers"),
    ("CAB", "Câbles et connectique", "Cables and connectors"),
    ("QUIN", "Quincaillerie", "Hardware"),
    ("PEINT", "Peinture et consommables", "Paint and consumables"),
]


class Command(BaseCommand):
    help = "Create default locations and item categories."

    def handle(self, *args, **opts):
        CompanySettings.get()
        for code, name, kind in LOCATIONS:
            Location.objects.get_or_create(code=code, defaults={"name": name, "kind": kind})
        for i, (code, fr, en) in enumerate(CATEGORIES):
            Category.objects.get_or_create(code=code, defaults={"name_fr": fr, "name_en": en, "sort_order": i})
        self.stdout.write(self.style.SUCCESS("Default locations and categories ready."))
