import json
from decimal import Decimal as D

from django.contrib.auth import get_user_model
from django.test import TestCase

from .design import DesignError, parse, save
from .models import Category, Item, PoleModel


def sec(**kw):
    base = {"shape": "straight", "item": None, "length_mm": 6000, "bottom_diameter_mm": 114.3,
            "top_diameter_mm": 114.3, "thickness_mm": 4, "joint": "welded", "overlap_mm": 0, "visible_coat": 0}
    base.update(kw)
    return base


class PoleDesignTests(TestCase):
    def setUp(self):
        self.pole = PoleModel.objects.create(code="P1", name_fr="Test")

    def test_height_with_slip_fit_overlap(self):
        s, c = parse(json.dumps({"sections": [
            sec(shape="conical", length_mm=5500, bottom_diameter_mm=180, top_diameter_mm=120),
            sec(shape="conical", length_mm=5000, bottom_diameter_mm=130, top_diameter_mm=70, joint="slip", overlap_mm=500),
        ], "coats": []}))
        save(self.pole, s, c)
        self.pole.refresh_from_db()
        self.assertEqual(self.pole.design_height_mm, 10000)
        self.assertEqual(self.pole.height_m, D("10"))

    def test_straight_tube_top_equals_bottom_and_first_joint_forced(self):
        s, _c = parse(json.dumps({"sections": [sec(top_diameter_mm=50, joint="slip", overlap_mm=300)], "coats": []}))
        self.assertEqual(s[0]["top_diameter_mm"], D("114.3"))
        self.assertEqual(s[0]["joint"], "welded")
        self.assertEqual(s[0]["overlap_mm"], 0)

    def test_steel_weight(self):
        s, c = parse(json.dumps({"sections": [sec()], "coats": []}))
        save(self.pole, s, c)
        # pi x (114.3 - 4) x 4 x 6000 mm3 x 7.85e-6 kg/mm3 = 65.3 kg
        self.assertAlmostEqual(float(self.pole.steel_weight_kg), 65.3, delta=0.2)

    def test_two_coats_and_two_tone(self):
        s, c = parse(json.dumps({"sections": [sec(visible_coat=1), sec(joint="sleeve", visible_coat=2)],
                                 "coats": [{"color_hex": "#20603d"}, {"color_hex": "#F6F6F6", "ral_code": "9016"}]}))
        save(self.pole, s, c)
        self.assertEqual([x.visible_coat for x in self.pole.sections.all()], [1, 2])
        self.assertEqual(self.pole.paint_coats.first().color_hex, "#20603D")

    def test_visible_coat_reset_with_one_coat(self):
        s, _c = parse(json.dumps({"sections": [sec(visible_coat=2)], "coats": [{"color_hex": "#000000"}]}))
        self.assertEqual(s[0]["visible_coat"], 0)

    def test_errors(self):
        for bad in ({"sections": [], "coats": []},
                    {"sections": [sec(thickness_mm=60)], "coats": []},
                    {"sections": [sec(length_mm=0)], "coats": []},
                    {"sections": [sec()], "coats": [{"color_hex": "red"}]},
                    {"sections": [sec()], "coats": [{"color_hex": "#000000"}] * 3}):
            with self.assertRaises(DesignError):
                parse(json.dumps(bad))

    def test_designer_page_save(self):
        admin = get_user_model().objects.create_superuser("a", password="x")
        self.client.force_login(admin)
        r = self.client.post("/pole-models/new/", {
            "code": "PL-NEW", "name_fr": "Nouveau", "construction": "mixed", "bracket_count": 1,
            "bracket_length_mm": 1500, "base_plate_mm": 400, "target_margin": 25, "is_active": "on",
            "design_json": json.dumps({"sections": [sec(shape="conical", length_mm=8000, bottom_diameter_mm=150, top_diameter_mm=60, thickness_mm=3),
                                                    sec(length_mm=1000, bottom_diameter_mm=60.3, thickness_mm=3, joint="sleeve")],
                                       "coats": [{"color_hex": "#293133"}]}),
        })
        self.assertEqual(r.status_code, 302)
        p = PoleModel.objects.get(code="PL-NEW")
        self.assertEqual(p.sections.count(), 2)
        self.assertEqual(p.height_m, D("9"))
        r = self.client.post(f"/pole-models/{p.pk}/copy/")
        self.assertEqual(PoleModel.objects.get(code="PL-NEW-COPIE").sections.count(), 2)

    def test_operator_read_only(self):
        op = get_user_model().objects.create_user("o", password="x")
        self.client.force_login(op)
        self.assertEqual(self.client.get(f"/pole-models/{self.pole.pk}/").status_code, 200)
        self.client.post(f"/pole-models/{self.pole.pk}/", {"code": "HACK", "name_fr": "x", "design_json": "{}"})
        self.pole.refresh_from_db()
        self.assertEqual(self.pole.code, "P1")
