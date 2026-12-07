import os

from django.conf import settings

from .models import CompanySettings, is_admin


def app_context(request):
    return {
        "company": CompanySettings.get(),
        "currency": settings.CURRENCY,
        "user_is_admin": is_admin(request.user) if hasattr(request, "user") else False,
        "test_copy": os.environ.get("SOLARPOLE_TEST_COPY") == "1",
    }
