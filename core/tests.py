from django.test import TestCase

# Create your tests here.


class LoginPageTests(TestCase):
    def test_username_box_does_not_capitalise_on_ipad(self):
        r = self.client.get("/login/")
        self.assertContains(r, 'autocapitalize="none"')
        self.assertContains(r, 'autocorrect="off"')

    def test_username_kept_after_wrong_password(self):
        r = self.client.post("/login/", {"username": "admin", "password": "wrong"})
        self.assertContains(r, 'value="admin"')


class LanguageRedirectTests(TestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        self.user = get_user_model().objects.create_user("op", password="x")
        self.client.force_login(self.user)

    def test_outside_site_is_refused(self):
        r = self.client.post("/language/", {"language": "en", "next": "https://evil.example.com/"})
        self.assertEqual(r.status_code, 302)
        self.assertNotIn("evil", r["Location"])

    def test_page_on_this_site_is_kept(self):
        r = self.client.post("/language/", {"language": "en", "next": "/items/"})
        self.assertEqual(r["Location"], "/items/")


class OperatorCostsTests(TestCase):
    """Operators do not see costs unless the company settings allow it."""

    def setUp(self):
        from decimal import Decimal

        from django.contrib.auth import get_user_model

        from catalogue.models import Category, Item
        from core.models import UserProfile
        User = get_user_model()
        self.operator = User.objects.create_user("op", password="x")
        self.admin = User.objects.create_user("boss", password="x")
        self.admin.profile.role = UserProfile.ADMIN
        self.admin.profile.save()
        cat = Category.objects.create(code="X", name_fr="X")
        Item.objects.create(code="TUB", name_fr="Tube", category=cat, avg_cost=Decimal("987654"))

    def test_operator_cannot_open_cost_pages(self):
        self.client.force_login(self.operator)
        for url in ("/analytics/", "/analytics/export.xlsx", "/purchasing/invoices/", "/purchasing/invoices/new/"):
            r = self.client.get(url)
            self.assertRedirects(r, "/", fetch_redirect_response=False, msg_prefix=url)

    def test_operator_does_not_see_average_cost(self):
        self.client.force_login(self.operator)
        r = self.client.get("/items/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "987")
        self.assertNotContains(r, "/analytics/")

    def test_admin_sees_costs(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get("/items/"), "987")
        self.assertEqual(self.client.get("/analytics/").status_code, 200)

    def test_setting_lets_operators_see_costs(self):
        from core.models import CompanySettings
        cs = CompanySettings.get()
        cs.operators_see_costs = True
        cs.save()
        self.client.force_login(self.operator)
        self.assertContains(self.client.get("/items/"), "987")
        self.assertEqual(self.client.get("/analytics/").status_code, 200)
