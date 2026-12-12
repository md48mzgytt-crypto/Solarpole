from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = _("Settings")

    def ready(self):
        from . import audit, signals  # noqa: F401
        audit.connect()
