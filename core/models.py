from django.conf import settings
from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import get_language, gettext_lazy as _


class BilingualNameMixin(models.Model):
    """Adds name_fr / name_en and a `name` property that follows the active language."""

    name_fr = models.CharField(_("name (French)"), max_length=200)
    name_en = models.CharField(_("name (English)"), max_length=200, blank=True)

    class Meta:
        abstract = True

    @property
    def name(self):
        if (get_language() or "fr").startswith("en") and self.name_en:
            return self.name_en
        return self.name_fr

    def __str__(self):
        code = getattr(self, "code", "")
        return f"{code} — {self.name}" if code else self.name


class CompanySettings(models.Model):
    """Single row holding company details and costing parameters."""

    company_name = models.CharField(_("company name"), max_length=200, default="")
    address = models.TextField(_("address"), blank=True)
    phone = models.CharField(_("phone"), max_length=100, blank=True)
    email = models.EmailField(_("email"), blank=True)
    niu = models.CharField(_("tax ID (NIU)"), max_length=50, blank=True)
    rccm = models.CharField(_("trade register (RCCM)"), max_length=50, blank=True)
    # Logo kept in the database (not on disk) so it survives redeploys on an online host.
    logo_data = models.BinaryField(_("logo"), blank=True, null=True, editable=False)
    logo_type = models.CharField(max_length=50, blank=True, editable=False)
    logo_version = models.PositiveIntegerField(default=0, editable=False)
    allow_negative_stock = models.BooleanField(
        _("allow negative stock"), default=False,
        help_text=_("Leave off: an issue larger than the stock available is refused."),
    )
    operators_see_costs = models.BooleanField(
        _("operators can see costs and amounts"), default=False,
        help_text=_("Leave off: only administrators see costs, stock values, margins, supplier invoices and analytics."),
    )

    class Meta:
        verbose_name = _("company settings")
        verbose_name_plural = _("company settings")

    def __str__(self):
        return self.company_name or str(_("Company settings"))

    @property
    def has_logo(self):
        return bool(self.logo_data)

    @classmethod
    def get(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj


class UserProfile(models.Model):
    ADMIN = "admin"
    OPERATOR = "operator"
    ROLE_CHOICES = [(ADMIN, _("Administrator")), (OPERATOR, _("Operator"))]

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    role = models.CharField(_("role"), max_length=20, choices=ROLE_CHOICES, default=OPERATOR)
    language = models.CharField(_("language"), max_length=5, choices=settings.LANGUAGES, default="fr")

    class Meta:
        verbose_name = _("user profile")
        verbose_name_plural = _("user profiles")

    def __str__(self):
        return f"{self.user} ({self.get_role_display()})"


def is_admin(user):
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    profile = getattr(user, "profile", None)
    return bool(profile and profile.role == UserProfile.ADMIN)


class DocumentSequence(models.Model):
    """Gap-free numbering per document type and year, e.g. BC-2026-0001."""

    prefix = models.CharField(max_length=10)
    year = models.PositiveIntegerField()
    last_number = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ("prefix", "year")

    @classmethod
    def next_number(cls, prefix, date=None):
        year = (date or timezone.localdate()).year
        with transaction.atomic():
            seq, _created = cls.objects.select_for_update().get_or_create(prefix=prefix, year=year)
            seq.last_number += 1
            seq.save(update_fields=["last_number"])
        return f"{prefix}-{year}-{seq.last_number:04d}"


def can_see_costs(user):
    """Administrators always see costs; operators only when the company settings allow it."""
    if is_admin(user):
        return True
    if not getattr(user, "is_authenticated", False):
        return False
    return CompanySettings.get().operators_see_costs
