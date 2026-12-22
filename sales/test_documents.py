"""The company's PDF documents: what they contain, the invoice number, service lines and pole photos."""
import io

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import translation
from PIL import Image

from catalogue.models import PolePhoto
from core.models import CompanySettings, UserProfile
from core.pdf import clean, render_pdf
from core.pdf_invoice import amount_in_words
from purchasing.models import PurchaseOrder, Supplier
from stock.models import InventoryCount
from stock.services import StockError, qty_on_hand

from . import documents, services
from .models import SalesOrder
from .tests import SalesTestBase


def png(colour="blue"):
    out = io.BytesIO()
    Image.new("RGB", (40, 60), colour).save(out, "PNG")
    return out.getvalue()


class DocumentTestBase(SalesTestBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.user)
        company = CompanySettings.get()
        company.company_name, company.bank_iban, company.logo_data = "Société Exemple", "CM00 TEST", png()
        company.save()

    def with_service(self, so, qty=2):
        so.lines.create(service="Installation avec agrégats", quantity=qty, unit_price=25000)
        return so

    def assertPDF(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")
        self.assertTrue(response.content.startswith(b"%PDF"))
        self.assertIn(b"/Times-Roman", response.content)
        self.assertNotIn(b"/Helvetica-Bold", response.content)


class DocumentTests(DocumentTestBase):
    def test_every_document_is_a_pdf_in_times(self):
        so = self.with_service(self.make_order())
        delivery = services.create_delivery(so, self.user, self.mag)
        services.create_invoice(so)
        po = PurchaseOrder.objects.create(number="BC-T", supplier=Supplier.objects.create(name="Fournisseur"),
                                          currency="USD", exchange_rate=600, created_by=self.user)
        po.lines.create(item=self.lamp, quantity=3, unit_price="12.5")
        count = InventoryCount.objects.create(number="INV-T", location=self.mag, created_by=self.user)
        for name, pk in [("sale_proforma", so.pk), ("sale_invoice", so.pk), ("sale_print", so.pk),
                         ("delivery_print", delivery.pk), ("order_print", po.pk), ("inventory_print", count.pk)]:
            with self.subTest(name):
                self.assertPDF(self.client.get(reverse(name, args=[pk])))

    def test_proforma_content(self):
        so = self.with_service(self.make_order(confirm=False))
        with translation.override("fr"):
            doc = documents.proforma(so)
        self.assertEqual(doc.title, "FACTURE PROFORMA")
        self.assertIn(("À", self.customer.name), doc.party)
        self.assertIn(("IBAN", "CM00 TEST"), doc.terms)
        self.assertEqual(doc.rows[-1][1:], ["Installation avec agrégats", "25\xa0000", "2", "50\xa0000"])
        self.assertEqual(doc.totals[-1], ("TOTAL FCFA", "TTC", "1\xa0250\xa0000"))

    def test_invoice_content(self):
        so = services.create_invoice(self.with_service(self.make_order(poles=0, lamps=5)))
        with translation.override("fr"):
            doc = documents.invoice(so)
            self.assertGreater(len(doc.render()), 1000)
        self.assertEqual(doc.customer, self.customer.name)
        self.assertEqual(doc.rows[0], ["Tête LED 30 W", "5", "60\xa0000", "300\xa0000"])
        self.assertEqual(doc.total, 350000)

    def test_stamp_printed_on_valid_invoices_only(self):
        def images(order):
            return documents.invoice(order).render().count(b"/Subtype /Image")
        so = services.create_invoice(self.make_order(poles=0))
        self.assertEqual(images(so), 1)  # the logo
        CompanySettings.objects.update(stamp_data=png("red"))  # a PDF stores two identical pictures only once
        self.assertEqual(images(so), 2)
        self.assertEqual(images(services.cancel(so)), 1)

    def test_stamp_added_and_removed_in_company_settings(self):
        url, page = reverse("company_stamp"), reverse("company_settings")
        data = {"company_name": "Société Exemple", "invoice_start": 1}
        UserProfile.objects.update_or_create(user=self.user, defaults={"role": UserProfile.ADMIN})
        self.client.post(page, {**data, "stamp": SimpleUploadedFile("s.png", png(), "image/png")})
        self.assertEqual(self.client.get(url)["Content-Type"], "image/jpeg")
        self.client.post(page, data)  # saving other details keeps the stamp
        self.assertTrue(CompanySettings.get().stamp_data)
        UserProfile.objects.filter(user=self.user).update(role=UserProfile.OPERATOR)
        self.assertNotEqual(self.client.get(url).status_code, 200)
        UserProfile.objects.filter(user=self.user).update(role=UserProfile.ADMIN)
        self.client.post(page, {**data, "remove_stamp": "on"})
        self.assertFalse(CompanySettings.get().stamp_data)

    def test_amount_in_words(self):
        for amount, words in [
            (0, "zéro franc CFA"), (1, "un franc CFA"), (71, "soixante et onze francs CFA"),
            (80, "quatre-vingts francs CFA"), (81, "quatre-vingt-un francs CFA"), (99, "quatre-vingt-dix-neuf francs CFA"),
            (200, "deux cents francs CFA"), (1121, "mille cent vingt et un francs CFA"),
            (80000, "quatre-vingt mille francs CFA"), (200000, "deux cent mille francs CFA"),
            (1000000, "un million de francs CFA"), (200000000, "deux cents millions de francs CFA"),
            (32300000, "trente-deux millions trois cent mille francs CFA"),
            (2000000001, "deux milliards un francs CFA"),
        ]:
            with self.subTest(amount):
                self.assertEqual(amount_in_words(amount), words)

    def test_long_order_goes_on_several_pages(self):
        so = self.make_order(confirm=False)
        for _i in range(80):
            self.with_service(so)
        self.assertGreater(render_pdf(documents.proforma(so)).count(b"/Type /Page\n"), 2)

    def test_letters_missing_from_the_font_do_not_break_the_document(self):
        self.assertEqual(clean("Œuvre d’Édéa – 5 €"), "Œuvre d’Édéa – 5 €")
        self.assertEqual(clean("ǎ路"), "a?")
        self.customer.name = "A & B <SARL> 路灯"
        self.customer.save()
        self.assertPDF(self.client.get(reverse("sale_proforma", args=[self.make_order().pk])))

    def test_unreadable_logo_is_left_out(self):
        CompanySettings.objects.update(logo_data=b"not a picture")
        self.assertPDF(self.client.get(reverse("sale_proforma", args=[self.make_order().pk])))


class InvoiceNumberTests(DocumentTestBase):
    def test_number_given_once(self):
        so = self.make_order()
        url = reverse("sale_action", args=[so.pk, "create-invoice"])
        self.client.post(url)
        so.refresh_from_db()
        first = so.invoice_number
        self.assertRegex(first, r"^0001$")
        self.client.post(url)
        so.refresh_from_db()
        self.assertEqual(so.invoice_number, first)
        self.assertEqual(services.create_invoice(self.make_order()).invoice_number[-4:], "0002")

    def test_continues_the_company_numbering_without_repeats(self):
        CompanySettings.objects.update(invoice_start=121)
        numbers = [services.create_invoice(self.make_order(poles=0)).invoice_number for _i in range(2)]
        CompanySettings.objects.update(invoice_start=5)  # a lower number never brings back a used one
        numbers.append(services.create_invoice(self.make_order(poles=0)).invoice_number)
        self.assertEqual(numbers, ["0121", "0122", "0123"])

    def test_draft_or_cancelled_order_has_no_invoice(self):
        so = self.make_order(confirm=False)
        with self.assertRaises(StockError):
            services.create_invoice(so)
        self.assertRedirects(self.client.get(reverse("sale_invoice", args=[so.pk])), reverse("sale_detail", args=[so.pk]))
        services.cancel(so)
        with self.assertRaises(StockError):
            services.create_invoice(so)


class ServiceLineTests(DocumentTestBase):
    def test_service_is_not_delivered_from_stock(self):
        so = self.with_service(self.make_order(poles=0, lamps=5))
        delivery = services.create_delivery(so, self.user, self.mag)
        self.assertEqual(delivery.lines.count(), 1)
        services.validate_delivery(delivery, self.user)
        so.refresh_from_db()
        self.assertEqual(so.status, SalesOrder.DELIVERED)
        self.assertEqual(qty_on_hand(self.lamp), 15)
        self.assertEqual(so.delivered_value, 5 * 60000 + 2 * 25000)
        with self.assertRaises(StockError):
            services.cancel(so)

    def test_order_of_services_only(self):
        so = self.with_service(self.make_order(poles=0, lamps=0, confirm=False))
        so = services.confirm(so)
        self.assertEqual(so.status, SalesOrder.DELIVERED)
        self.assertEqual(self.client.get(reverse("sale_detail", args=[so.pk])).status_code, 200)
        self.assertEqual(services.cancel(so).status, SalesOrder.CANCELLED)

    def test_typed_on_the_order_form(self):
        data = {"customer_name": "Client", "date": "2026-12-22", "lines-TOTAL_FORMS": "1", "lines-INITIAL_FORMS": "0",
                "lines-MIN_NUM_FORMS": "1", "lines-MAX_NUM_FORMS": "1000", "lines-0-service": " Frais  d'installation ",
                "lines-0-quantity": "170", "lines-0-unit_price": "25000"}
        self.client.post(reverse("sale_new"), {**data, "lines-0-item": self.lamp.code})
        self.assertFalse(SalesOrder.objects.exists())
        self.client.post(reverse("sale_new"), data)
        so = SalesOrder.objects.get()
        self.assertEqual(so.lines.get().service, "Frais d'installation")
        self.assertEqual(so.total, 4250000)


class PolePhotoTests(DocumentTestBase):
    def upload(self, content):
        return self.client.post(reverse("pole_photo_upload", args=[self.pm.pk]),
                                {"photo": SimpleUploadedFile("p.png", content, "image/png")})

    def test_admin_adds_photo_shown_on_documents(self):
        UserProfile.objects.update_or_create(user=self.user, defaults={"role": UserProfile.ADMIN})
        self.upload(b"not a picture")
        self.assertFalse(PolePhoto.objects.exists())
        self.upload(png())
        self.upload(png())
        self.assertEqual(PolePhoto.objects.get().version, 2)
        self.assertContains(self.client.get(reverse("pole_model_edit", args=[self.pm.pk])), "/photo/?v=2")
        self.assertEqual(self.client.get(reverse("pole_photo", args=[self.pm.pk]))["Content-Type"], "image/jpeg")
        self.assertIsInstance(documents.proforma(self.make_order()).rows[0][0], bytes)

    def test_operator_cannot_change_photo(self):
        UserProfile.objects.update_or_create(user=self.user, defaults={"role": UserProfile.OPERATOR})
        self.upload(png())
        self.assertFalse(PolePhoto.objects.exists())
