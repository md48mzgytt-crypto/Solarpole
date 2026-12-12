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


class LoginLockTests(TestCase):
    """5 wrong passwords lock the username for 15 minutes, on every login page."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        self.user = get_user_model().objects.create_user("admin", password="right-password")

    def _fail(self, times, username="admin"):
        for _ in range(times):
            self.client.post("/login/", {"username": username, "password": "wrong"})

    def test_four_wrong_passwords_still_allow_login(self):
        self._fail(4)
        r = self.client.post("/login/", {"username": "admin", "password": "right-password"})
        self.assertEqual(r.status_code, 302)

    def test_fifth_wrong_password_locks_even_the_right_password(self):
        self._fail(5)
        r = self.client.post("/login/", {"username": "admin", "password": "right-password"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "15")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_lock_ignores_capital_letters(self):
        self._fail(5, "Admin")
        r = self.client.post("/login/", {"username": "admin", "password": "right-password"})
        self.assertEqual(r.status_code, 200)

    def test_admin_login_page_is_locked_too(self):
        from django.contrib.auth import authenticate
        self._fail(5)
        self.assertIsNone(authenticate(username="admin", password="right-password"))

    def test_lock_ends_after_15_minutes(self):
        from datetime import timedelta
        from unittest import mock

        from django.utils import timezone
        self._fail(5)
        later = timezone.now() + timedelta(minutes=16)
        with mock.patch("django.utils.timezone.now", return_value=later):
            r = self.client.post("/login/", {"username": "admin", "password": "right-password"})
        self.assertEqual(r.status_code, 302)

    def test_good_login_resets_the_counter(self):
        from core.models import LoginLock
        self._fail(3)
        self.client.post("/login/", {"username": "admin", "password": "right-password"})
        self.assertEqual(LoginLock.objects.get(username="admin").failures, 0)

    def test_unknown_username_is_counted_without_saying_it_does_not_exist(self):
        from core.models import LoginLock
        self._fail(2, "nobody")
        self.assertEqual(LoginLock.objects.get(username="nobody").failures, 2)

    def test_lock_is_recorded_and_admin_can_unlock(self):
        from core.models import AuditEntry, LoginLock, UserProfile
        from django.contrib.auth import get_user_model
        self._fail(5)
        self.assertTrue(AuditEntry.objects.filter(action=AuditEntry.LOCKED, object_repr="admin").exists())
        boss = get_user_model().objects.create_user("boss", password="x")
        boss.profile.role = UserProfile.ADMIN
        boss.profile.save()
        self.client.force_login(boss)
        lock = LoginLock.objects.get(username="admin")
        self.client.post(f"/settings/activity/unlock/{lock.pk}/")
        self.client.logout()
        r = self.client.post("/login/", {"username": "admin", "password": "right-password"})
        self.assertEqual(r.status_code, 302)
        self.assertTrue(AuditEntry.objects.filter(action=AuditEntry.UNLOCKED, username="boss").exists())


class ActivityLogTests(TestCase):
    """Who created, changed or cancelled what — visible to administrators only."""

    def setUp(self):
        from django.contrib.auth import get_user_model

        from core.models import UserProfile
        User = get_user_model()
        self.operator = User.objects.create_user("op", password="x")
        self.boss = User.objects.create_user("boss", password="x")
        self.boss.profile.role = UserProfile.ADMIN
        self.boss.profile.save()

    def test_operator_cannot_open_the_log(self):
        self.client.force_login(self.operator)
        r = self.client.get("/settings/activity/")
        self.assertRedirects(r, "/", fetch_redirect_response=False)

    def test_change_made_in_a_screen_records_who_and_what(self):
        from core.models import AuditEntry
        self.client.force_login(self.boss)
        self.client.post("/sales/customers/new/", {"name": "Mairie de Douala", "is_active": "on"})
        e = AuditEntry.objects.filter(object_type="sales.customer", action=AuditEntry.CREATED).first()
        self.assertIsNotNone(e, "customer creation not recorded")
        self.assertEqual(e.username, "boss")
        self.assertEqual(e.user, self.boss)

    def test_settings_change_shows_old_and_new_value(self):
        from core.models import AuditEntry, CompanySettings
        from core.audit import set_current_request
        from django.test import RequestFactory
        s = CompanySettings.get()
        request = RequestFactory().get("/")
        request.user = self.boss
        set_current_request(request)
        try:
            s.allow_negative_stock = True
            s.save()
        finally:
            set_current_request(None)
        e = AuditEntry.objects.filter(object_type="core.companysettings", action=AuditEntry.CHANGED).latest("pk")
        self.assertEqual(e.username, "boss")
        self.assertEqual(e.changes, {"allow_negative_stock": [False, True]})
        self.client.force_login(self.boss)
        r = self.client.get("/settings/activity/")
        self.assertContains(r, "<strong>Oui</strong>")

    def test_cancelling_is_recorded_as_cancelled(self):
        from datetime import date

        from core.models import AuditEntry
        from sales.models import Customer, SalesOrder
        c = Customer.objects.create(name="Client")
        o = SalesOrder.objects.create(number="BV-2026-0001", customer=c, date=date(2026, 12, 1),
                                      created_by=self.boss)
        o.status = SalesOrder.CANCELLED
        o.save(update_fields=["status"])
        e = AuditEntry.objects.filter(object_type="sales.salesorder").latest("pk")
        self.assertEqual(e.action, AuditEntry.CANCELLED)
        self.assertEqual(e.username, "")  # done outside a screen: shown as "System"

    def test_password_is_never_written_in_the_log(self):
        from core.models import AuditEntry
        self.operator.set_password("new-secret-password")
        self.operator.save()
        e = AuditEntry.objects.filter(object_type="auth.user", action=AuditEntry.CHANGED).latest("pk")
        self.assertNotIn("new-secret", str(e.changes))
        self.assertNotIn("pbkdf2", str(e.changes))
        self.assertIn("password", e.changes)

    def test_log_page_opens_for_admin(self):
        self.client.force_login(self.boss)
        r = self.client.get("/settings/activity/?action=created&type=auth.user")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "boss")
