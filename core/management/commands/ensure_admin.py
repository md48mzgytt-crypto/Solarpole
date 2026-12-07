"""Creates the first administrator from SOLARPOLE_ADMIN_USER / SOLARPOLE_ADMIN_PASSWORD if no user exists yet."""
import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Create the first administrator from environment variables (online installs)."

    def handle(self, *args, **opts):
        User = get_user_model()
        if User.objects.exists():
            return
        username = os.environ.get("SOLARPOLE_ADMIN_USER")
        password = os.environ.get("SOLARPOLE_ADMIN_PASSWORD")
        if not (username and password):
            self.stdout.write("No user yet: set SOLARPOLE_ADMIN_USER and SOLARPOLE_ADMIN_PASSWORD, then redeploy.")
            return
        User.objects.create_superuser(username=username, password=password, email="")
        self.stdout.write(self.style.SUCCESS(f"Administrator '{username}' created. Change the password after the first login."))
