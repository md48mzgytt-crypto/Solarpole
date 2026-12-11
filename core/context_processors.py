import os

from django.conf import settings

from .models import CompanySettings, can_see_costs, is_admin


def app_context(request):
    return {
        "company": CompanySettings.get(),
        "currency": settings.CURRENCY,
        "user_is_admin": is_admin(request.user) if hasattr(request, "user") else False,
        "show_costs": can_see_costs(request.user) if hasattr(request, "user") else False,
        "test_copy": os.environ.get("SOLARPOLE_TEST_COPY") == "1",
    }
