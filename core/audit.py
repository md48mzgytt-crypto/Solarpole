"""Activity log: records who created, changed, cancelled or deleted the important records.

Works with Django signals, so the stock, purchasing and production rules themselves are not touched.
The person doing the change is taken from the current web request (see CurrentUserMiddleware);
work done outside a request (background photo download, commands) is recorded as "System".
"""
import threading

from django.apps import apps
from django.db import models
from django.db.models.signals import post_delete, post_save, pre_save

_local = threading.local()

# Records followed by the activity log (app_label.ModelName).
TRACKED_MODELS = [
    "stock.StockMovement", "stock.InventoryCount", "stock.Location",
    "purchasing.Supplier", "purchasing.PurchaseOrder", "purchasing.Receipt", "purchasing.PoleImport",
    "purchasing.SupplierInvoice", "purchasing.SupplierPayment",
    "production.ProductionOrder", "production.FinishedPole", "production.CostSettings",
    "sales.Customer", "sales.SalesOrder", "sales.Delivery", "sales.CustomerPayment",
    "catalogue.Item", "catalogue.Category", "catalogue.PoleModel",
    "core.CompanySettings", "core.UserProfile", "auth.User",
]
# Fields never recorded: technical, too noisy, or secret (only "changed" is shown for a password).
IGNORED_FIELDS = {"id", "last_login", "logo_version", "logo_type"}
SECRET_FIELDS = {"password"}


# --- who is doing it ------------------------------------------------------
def set_current_request(request):
    _local.request = request


def current_user():
    request = getattr(_local, "request", None)
    user = getattr(request, "user", None) if request is not None else None
    if user is not None and getattr(user, "is_authenticated", False):
        return user
    return None


class CurrentUserMiddleware:
    """Remembers the current request so the activity log knows who made a change."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        set_current_request(request)
        try:
            return self.get_response(request)
        finally:
            set_current_request(None)


# --- writing entries ---------------------------------------------------------
def log_event(action, *, object_type="", object_id="", object_repr="", changes=None, user=None, username=None):
    from .models import AuditEntry
    user = user or current_user()
    return AuditEntry.objects.create(
        user=user, username=user.get_username() if user else (username or ""),
        action=action, object_type=object_type, object_id=str(object_id or ""),
        object_repr=str(object_repr or "")[:200], changes=changes or {},
    )


def _label(instance):
    return f"{instance._meta.app_label}.{instance._meta.model_name}"


def _fields(model):
    return [f for f in model._meta.concrete_fields
            if f.name not in IGNORED_FIELDS and not isinstance(f, models.BinaryField)]


def _as_text(instance, field):
    if field.name in SECRET_FIELDS:
        return "•••"
    if field.is_relation:
        related = getattr(instance, field.name, None)
        return "" if related is None else str(related)[:120]
    value = field.value_from_object(instance)
    if value is None:
        return ""
    if isinstance(value, bool):
        return value
    return str(value)[:300]


def _before_save(sender, instance, raw=False, update_fields=None, **kwargs):
    instance._audit_old = None
    if raw or instance._state.adding or instance.pk is None:
        return
    fields = _fields(sender)
    if update_fields:
        fields = [f for f in fields if f.name in update_fields or f.attname in update_fields]
    old = sender._base_manager.filter(pk=instance.pk).first()
    if old is not None:
        instance._audit_old = {f.name: _as_text(old, f) for f in fields}


def _after_save(sender, instance, created, raw=False, **kwargs):
    from .models import AuditEntry
    if raw:
        return
    if created:
        log_event(AuditEntry.CREATED, object_type=_label(instance), object_id=instance.pk, object_repr=instance)
        return
    old = getattr(instance, "_audit_old", None)
    instance._audit_old = None
    if not old:
        return
    changes = {}
    for f in _fields(sender):
        if f.name in old:
            new = _as_text(instance, f)
            if f.name in SECRET_FIELDS:
                if getattr(instance, "_password", None) is not None:  # set_password() was called
                    changes[f.name] = ["•••", "•••"]
            elif new != old[f.name]:
                changes[f.name] = [old[f.name], new]
    if not changes:
        return
    action = AuditEntry.CHANGED
    if "status" in changes and changes["status"][1] == "cancelled":
        action = AuditEntry.CANCELLED
    log_event(action, object_type=_label(instance), object_id=instance.pk, object_repr=instance, changes=changes)


def _after_delete(sender, instance, **kwargs):
    from .models import AuditEntry
    log_event(AuditEntry.DELETED, object_type=_label(instance), object_id=instance.pk, object_repr=instance)


def _logged_in(sender, request, user, **kwargs):
    from .models import AuditEntry
    log_event(AuditEntry.LOGIN, object_type="auth.user", object_id=user.pk, object_repr=user.get_username(), user=user)


def connect():
    from django.contrib.auth.signals import user_logged_in
    for label in TRACKED_MODELS:
        model = apps.get_model(label)
        uid = f"audit:{label}"
        pre_save.connect(_before_save, sender=model, dispatch_uid=uid + ":pre")
        post_save.connect(_after_save, sender=model, dispatch_uid=uid + ":post")
        post_delete.connect(_after_delete, sender=model, dispatch_uid=uid + ":del")
    user_logged_in.connect(_logged_in, dispatch_uid="audit:login")


# --- reading entries ------------------------------------------------------------
def type_name(object_type):
    """Translated name of a record type, e.g. 'sales.salesorder' → 'sales order'."""
    try:
        return str(apps.get_model(object_type)._meta.verbose_name)
    except (LookupError, ValueError):
        return object_type


def describe_changes(entry):
    """[(field label, old, new)] with translated field names and choice labels."""
    try:
        model = apps.get_model(entry.object_type)
    except (LookupError, ValueError):
        model = None
    rows = []
    for name, value in (entry.changes or {}).items():
        label, old, new = name, value, None
        if isinstance(value, list) and len(value) == 2:
            old, new = value
        field = None
        if model is not None:
            try:
                field = model._meta.get_field(name)
            except Exception:  # noqa: BLE001
                field = None
        if field is not None:
            label = str(field.verbose_name)
            if field.choices:
                choices = {str(k): str(v) for k, v in field.flatchoices}
                old = choices.get(str(old), old) if old is not None else old
                new = choices.get(str(new), new) if new is not None else new
        rows.append((label, _show(old), _show(new) if new is not None else None))
    return rows


def _show(value):
    from django.utils.translation import gettext as _
    if value is True:
        return _("Yes")
    if value is False:
        return _("No")
    return "—" if value in ("", None) else value
