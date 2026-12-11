import io
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from catalogue.models import Category, Item
from core.models import UserProfile
from stock.models import Location, MovementKind
from stock.services import post_in

from . import services
from .models import LampPhoto, LampSeries, LampVariant
from .roadsmart import SERIES


def png_bytes(size=(2400, 1200), mode="RGBA"):
    buf = io.BytesIO()
    Image.new(mode, size, (200, 50, 50, 128) if mode == "RGBA" else (200, 50, 50)).save(buf, "PNG")
    return buf.getvalue()


class LampServiceTests(TestCase):
    def test_load_catalogue_creates_all_series_once_and_keeps_edits(self):
        n_series, n_variants = services.load_catalogue()
        self.assertEqual(n_series, len(SERIES))
        self.assertEqual(n_variants, sum(len(s["variants"]) for s in SERIES))
        self.assertEqual(set(LampSeries.objects.values_list("architecture", flat=True)),
                         {"all_in_one", "all_in_two", "split"})
        st2 = LampSeries.objects.get(code="ST2")
        st2.summary_fr = "Mon texte"
        st2.save()
        self.assertEqual(services.load_catalogue(), (0, 0))
        st2.refresh_from_db()
        self.assertEqual(st2.summary_fr, "Mon texte")
        v = LampVariant.objects.get(model_code="ST2-260")
        self.assertEqual((v.lumens, v.battery_wh, v.pole_top_mm), (25000, 1920, 76))

    def test_photo_is_resized_to_jpeg(self):
        services.load_catalogue()
        s = LampSeries.objects.get(code="RSK")
        p = services.add_photo(s, png_bytes())
        self.assertEqual(p.content_type, "image/jpeg")
        self.assertEqual((p.width, p.height), (1600, 800))
        self.assertTrue(bytes(p.data).startswith(b"\xff\xd8"))

    def test_bad_file_refused(self):
        services.load_catalogue()
        with self.assertRaises(services.PhotoError):
            services.add_photo(LampSeries.objects.first(), b"not an image")

    def test_fetch_manufacturer_photos_skips_existing_and_survives_failures(self):
        services.load_catalogue()
        s = LampSeries.objects.get(code="ST2")
        urls = next(x["photos"] for x in SERIES if x["code"] == "ST2")
        calls = []

        def fake_download(url):
            calls.append(url)
            if url == urls[1]:
                raise OSError("refused")
            return png_bytes((800, 600), "RGB")

        added, failed = services.fetch_manufacturer_photos(s, download=fake_download)
        self.assertEqual((added, failed), (len(urls) - 1, 1))
        calls.clear()
        added, failed = services.fetch_manufacturer_photos(s, download=fake_download)
        self.assertEqual(calls, [urls[1]])  # only the missing one is tried again
        self.assertEqual(s.visible_photos.first().source_url, urls[0])


@override_settings(LAMP_PHOTO_AUTO_FETCH=False)
class LampViewTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_user("boss", password="x")
        UserProfile.objects.update_or_create(user=self.admin, defaults={"role": UserProfile.ADMIN})
        self.op = get_user_model().objects.create_user("op", password="x")
        UserProfile.objects.update_or_create(user=self.op, defaults={"role": UserProfile.OPERATOR})

    def test_admin_loads_catalogue_and_views_product_page(self):
        self.client.login(username="boss", password="x")
        self.assertContains(self.client.get(reverse("lamp_catalogue")), "RoadSmart")
        self.client.post(reverse("lamp_load_catalogue"))
        st2 = LampSeries.objects.get(code="ST2")
        services.add_photo(st2, png_bytes((400, 300), "RGB"))
        r = self.client.get(reverse("lamp_catalogue"))
        self.assertContains(r, "Solar Star Light II")
        self.assertContains(r, "Sailing")
        r = self.client.get(reverse("lamp_detail", args=[st2.pk]))
        self.assertContains(r, "ST2-260")
        self.assertContains(r, "25 000")
        photo = st2.photos.get()
        r = self.client.get(reverse("lamp_photo", args=[photo.pk]))
        self.assertEqual(r["Content-Type"], "image/jpeg")
        for name in ("lamp_edit", "lamp_photos"):
            self.assertEqual(self.client.get(reverse(name, args=[st2.pk])).status_code, 200)
        for t in ("all_in_one", "all_in_two", "split"):
            self.assertEqual(self.client.get(reverse("lamp_catalogue") + f"?type={t}").status_code, 200)

    def test_operator_can_view_but_not_change(self):
        services.load_catalogue()
        st2 = LampSeries.objects.get(code="ST2")
        self.client.login(username="op", password="x")
        self.assertEqual(self.client.get(reverse("lamp_detail", args=[st2.pk])).status_code, 200)
        self.assertRedirects(self.client.get(reverse("lamp_edit", args=[st2.pk])), reverse("dashboard"))
        self.client.post(reverse("lamp_photos", args=[st2.pk]), {"upload": "1"})
        self.client.post(reverse("lamp_fetch_photos", args=[st2.pk]))
        self.assertFalse(LampPhoto.objects.exists())

    def test_upload_hide_and_link_stock_item(self):
        services.load_catalogue()
        st2 = LampSeries.objects.get(code="ST2")
        self.client.login(username="boss", password="x")
        f = io.BytesIO(png_bytes((300, 300), "RGB"))
        f.name = "lamp.png"
        self.client.post(reverse("lamp_photos", args=[st2.pk]), {"upload": "1", "photos": [f], "caption": "Vue"})
        photo = st2.photos.get()
        self.client.post(reverse("lamp_photos", args=[st2.pk]), {"photo": photo.pk, "toggle": "1"})
        photo.refresh_from_db()
        self.assertTrue(photo.is_hidden)
        self.assertIsNone(st2.cover)
        # ST2-60 got its own stock item when the catalogue was loaded: the page shows the quantity in stock
        item = Item.objects.get(code="ST2-60")
        self.assertEqual(LampVariant.objects.get(model_code="ST2-60").item, item)
        post_in(item=item, location=Location.objects.create(code="MAG", name="Magasin"), quantity=7, unit_cost=100000,
                kind=MovementKind.OPENING, user=self.admin)
        v = LampVariant.objects.get(model_code="ST2-60")
        data = {"code": "ST2", "name": st2.name, "brand": "RoadSmart", "architecture": "all_in_one", "is_active": "on",
                "sort_order": "10", "summary_fr": st2.summary_fr,
                "variants-TOTAL_FORMS": str(st2.variants.count() + 1), "variants-INITIAL_FORMS": str(st2.variants.count()),
                "variants-MIN_NUM_FORMS": "0", "variants-MAX_NUM_FORMS": "1000"}
        for i, var in enumerate(st2.variants.all()):
            data.update({f"variants-{i}-id": var.pk, f"variants-{i}-model_code": var.model_code,
                         f"variants-{i}-lumens": var.lumens or "", f"variants-{i}-sort_order": var.sort_order,
                         f"variants-{i}-item": item.pk if var.pk == v.pk else ""})
        data[f"variants-{st2.variants.count()}-sort_order"] = "0"  # the empty extra row, as the browser sends it
        r = self.client.post(reverse("lamp_edit", args=[st2.pk]), data)
        self.assertRedirects(r, reverse("lamp_detail", args=[st2.pk]))
        v.refresh_from_db()
        self.assertEqual(v.item, item)
        self.assertEqual(st2.variants.count(), 6)  # the empty extra row did not create anything
        self.assertContains(self.client.get(reverse("lamp_detail", args=[st2.pk])), "7 pc")


class LampItemTests(TestCase):
    def test_every_lamp_configuration_becomes_a_sellable_item(self):
        cat = Category.objects.create(code="X", name_fr="X")
        existing = Item.objects.create(code="ST2-60", name_fr="Mon nom", category=cat)
        services.load_catalogue()
        self.assertFalse(LampVariant.objects.filter(item__isnull=True).exists())
        v = LampVariant.objects.get(model_code="ST2-60")
        self.assertEqual(v.item, existing)  # an existing item with the same code is linked, not changed
        existing.refresh_from_db()
        self.assertEqual(existing.name_fr, "Mon nom")
        other = LampVariant.objects.get(model_code="ST2-100").item
        self.assertEqual(other.category.code, services.LAMP_CATEGORY)
        self.assertIn("RoadSmart ST2-100", other.name_fr)
        self.assertEqual(services.ensure_lamp_items(), 0)  # nothing left to do


class AutoPhotoDownloadTests(TestCase):
    """Opening the catalogue downloads the real RoadSmart photos by itself (in the background)."""

    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user("op", password="x")
        self.client.force_login(self.user)
        services.load_catalogue()
        self.calls = []

        def fake_download(url):
            self.calls.append(url)
            return png_bytes((800, 600), "RGB")

        patches = [mock.patch.object(services, "_download", fake_download),
                   mock.patch.object(services, "run_in_background", lambda fn: fn())]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_catalogue_fetches_every_series_photos_once(self):
        expected = sum(len(s.get("photos", [])) for s in SERIES)
        self.client.get(reverse("lamp_catalogue"))
        self.assertEqual(LampPhoto.objects.count(), expected)
        self.assertEqual(services.series_missing_photos().count(), 0)
        self.calls.clear()
        self.client.get(reverse("lamp_catalogue"))
        self.assertEqual(self.calls, [])  # nothing missing: nothing downloaded again

    def test_automatic_try_at_most_every_six_hours(self):
        with mock.patch.object(services, "fetch_all_manufacturer_photos", return_value=(0, 3)) as f:
            self.client.get(reverse("lamp_catalogue"))
            self.client.get(reverse("lamp_catalogue"))
        self.assertEqual(f.call_count, 1)

    def test_admin_button_retries(self):
        UserProfile.objects.filter(user=self.user).update(role=UserProfile.ADMIN)
        cache.add(services.AUTO_FETCH_KEY, 1)  # automatic try already used
        r = self.client.post(reverse("lamp_fetch_all_photos"))
        self.assertRedirects(r, reverse("lamp_catalogue"), fetch_redirect_response=False)
        self.assertTrue(LampPhoto.objects.exists())
