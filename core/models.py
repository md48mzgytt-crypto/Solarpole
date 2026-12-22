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
    contact_name = models.CharField(_("contact person"), max_length=100, blank=True)
    activity = models.TextField(_("activity line"), blank=True,
                                help_text=_("Printed under the company name at the top of invoices."))
    city = models.CharField(_("city"), max_length=60, blank=True, default="Douala",
                            help_text=_("Written before the date on invoices."))
    invoice_start = models.PositiveIntegerField(
        _("next invoice number"), default=1,
        help_text=_("To continue your own numbering: if your last invoice is 120, enter 121. A number is never used twice."))
    # Terms and bank details printed at the bottom of quotes and invoices; an empty one is not printed.
    payment_terms = models.CharField(_("payment due"), max_length=100, blank=True, default="100% avant expédition")
    quote_validity = models.CharField(_("quote valid for"), max_length=50, blank=True, default="07 jours")
    payment_method = models.CharField(_("payment by"), max_length=100, blank=True, default="Virement")
    transport_mode = models.CharField(_("transport"), max_length=100, blank=True, default="Transport routier")
    origin_country = models.CharField(_("country of origin of the products"), max_length=60, blank=True, default="CAMEROUN")
    bank_name = models.CharField(_("bank"), max_length=100, blank=True)
    bank_swift = models.CharField(_("SWIFT code"), max_length=20, blank=True)
    bank_code = models.CharField(_("bank code"), max_length=20, blank=True)
    bank_account = models.CharField(_("account number"), max_length=50, blank=True)
    bank_account_name = models.CharField(_("account name"), max_length=100, blank=True)
    bank_iban = models.CharField(_("IBAN"), max_length=50, blank=True)
    # Logo kept in the database (not on disk) so it survives redeploys on an online host.
    logo_data = models.BinaryField(_("logo"), blank=True, null=True, editable=False)
    logo_type = models.CharField(max_length=50, blank=True, editable=False)
    logo_version = models.PositiveIntegerField(default=0, editable=False)
    stamp_data = models.BinaryField(_("company stamp"), blank=True, null=True, editable=False)  # JPEG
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

    @classmethod
    def next_invoice_number(cls):
        """0121, 0122…: one series that never restarts, beginning at the number given in the company settings."""
        with transaction.atomic():
            seq, _created = cls.objects.select_for_update().get_or_create(prefix="FACTURE", year=0)
            seq.last_number = max(seq.last_number + 1, CompanySettings.get().invoice_start)
            seq.save(update_fields=["last_number"])
        return f"{seq.last_number:04d}"


def can_see_costs(user):
    """Administrators always see costs; operators only when the company settings allow it."""
    if is_admin(user):
        return True
    if not getattr(user, "is_authenticated", False):
        return False
    return CompanySettings.get().operators_see_costs


class LoginLock(models.Model):
    """Wrong-password counter per username. After too many failures the username is locked for a while.

    Rows are never deleted: a successful login or an administrator's unlock simply resets the counter.
    """

    username = models.CharField(_("username"), max_length=150, unique=True)
    failures = models.PositiveIntegerField(_("wrong passwords"), default=0)
    first_failure = models.DateTimeField(null=True, blank=True)
    last_failure = models.DateTimeField(_("last wrong password"), null=True, blank=True)
    locked_until = models.DateTimeField(_("locked until"), null=True, blank=True)
    last_ip = models.CharField(_("last address"), max_length=64, blank=True)

    class Meta:
        verbose_name = _("login lock")
        verbose_name_plural = _("login locks")
        ordering = ["-last_failure"]

    def __str__(self):
        return self.username

    @property
    def is_locked(self):
        return bool(self.locked_until and self.locked_until > timezone.now())


class AuditEntry(models.Model):
    """One line of the activity log: who created, changed or cancelled what, and when. Never edited or deleted."""

    CREATED = "created"
    CHANGED = "changed"
    CANCELLED = "cancelled"
    DELETED = "deleted"
    LOGIN = "login"
    LOCKED = "locked"
    UNLOCKED = "unlocked"
    ACTION_CHOICES = [
        (CREATED, _("Created")), (CHANGED, _("Changed")), (CANCELLED, _("Cancelled")), (DELETED, _("Deleted")),
        (LOGIN, _("Logged in")), (LOCKED, _("Login locked")), (UNLOCKED, _("Login unlocked")),
    ]

    created_at = models.DateTimeField(_("date"), auto_now_add=True, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name=_("user"), on_delete=models.SET_NULL,
                             null=True, blank=True, related_name="+")
    username = models.CharField(_("user"), max_length=150, blank=True)
    action = models.CharField(_("action"), max_length=12, choices=ACTION_CHOICES, db_index=True)
    object_type = models.CharField(_("record type"), max_length=100, blank=True, db_index=True)
    object_id = models.CharField(max_length=50, blank=True)
    object_repr = models.CharField(_("record"), max_length=200, blank=True)
    changes = models.JSONField(_("changes"), default=dict, blank=True)

    class Meta:
        verbose_name = _("activity log entry")
        verbose_name_plural = _("activity log")
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"{self.created_at:%d/%m/%Y %H:%M} {self.username} {self.action} {self.object_repr}"
