from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class LampsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "lamps"
    verbose_name = _("Lamp catalogue")
