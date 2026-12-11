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
