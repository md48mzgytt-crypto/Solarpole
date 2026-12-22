from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.db.models import DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import redirect, render
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from django.utils.http import url_has_allowed_host_and_scheme

from catalogue.models import Item
from purchasing.models import PurchaseOrder, Receipt, SupplierInvoice, SupplierPayment
from production.models import FinishedPole
from sales.models import SalesOrder
from stock.models import StockMovement

from .forms import CompanySettingsForm
from .models import CompanySettings
from .permissions import admin_required

ZERO = Decimal("0")


def items_with_stock():
    """Items annotated with total stock quantity (all locations)."""
    stock_sq = (StockMovement.objects.filter(item=OuterRef("pk")).values("item")
                .annotate(t=Sum("quantity")).values("t"))
    return Item.objects.annotate(
        stock=Coalesce(Subquery(stock_sq, output_field=DecimalField(max_digits=14, decimal_places=3)),
                       Value(ZERO), output_field=DecimalField(max_digits=14, decimal_places=3))
    )


def dashboard(request):
    items = list(items_with_stock().filter(is_active=True).select_related("category"))
    stock_value = sum((i.stock * i.avg_cost for i in items), ZERO)
    low = [i for i in items if i.min_stock > 0 and i.stock < i.min_stock]
    open_orders = (PurchaseOrder.objects.filter(status__in=[PurchaseOrder.SENT, PurchaseOrder.PARTIAL])
                   .select_related("supplier"))
    draft_receipts = Receipt.objects.filter(status=Receipt.DRAFT).select_related("order__supplier")

    invoiced = SupplierInvoice.objects.aggregate(t=Sum("amount"))["t"] or ZERO
    paid = SupplierPayment.objects.aggregate(t=Sum("amount"))["t"] or ZERO
    today = timezone.localdate()
    overdue = [inv for inv in SupplierInvoice.objects.filter(due_date__lt=today).select_related("supplier")
               if inv.balance > 0]

    by_category = {}
    for i in items:
        by_category.setdefault(i.category.name, ZERO)
        by_category[i.category.name] += i.stock * i.avg_cost
    by_category = sorted(by_category.items(), key=lambda kv: kv[1], reverse=True)

    month_start = today.replace(day=1)
    month_purchases = (StockMovement.objects.filter(kind="receipt", date__gte=month_start)
                       .aggregate(t=Sum(F("quantity") * F("unit_cost")))["t"] or ZERO)

    poles_in_stock = FinishedPole.objects.filter(status=FinishedPole.IN_STOCK, qc_passed=True).count()
    to_deliver = (SalesOrder.objects.filter(status__in=[SalesOrder.CONFIRMED, SalesOrder.PARTIAL])
                  .select_related("customer").order_by("expected_date", "date"))

    return render(request, "dashboard.html", {
        "poles_in_stock": poles_in_stock, "to_deliver": to_deliver[:8], "to_deliver_count": to_deliver.count(),
        "stock_value": stock_value, "item_count": len(items), "low_items": low[:10], "low_count": len(low),
        "open_orders": open_orders[:8], "open_order_count": open_orders.count(),
        "draft_receipts": draft_receipts, "payables": invoiced - paid, "overdue": overdue[:8],
        "by_category": by_category, "month_purchases": month_purchases,
        "recent": StockMovement.objects.select_related("item", "location")[:10],
    })


@login_not_required
@require_POST
def set_language(request):
    lang = request.POST.get("language", "fr")
    if lang not in ("fr", "en"):
        lang = "fr"
    if request.user.is_authenticated and hasattr(request.user, "profile"):
        request.user.profile.language = lang
        request.user.profile.save(update_fields=["language"])
    translation.activate(lang)
    target = request.POST.get("next") or ""
    if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()},
                                           require_https=request.is_secure()):
        target = "dashboard"
    response = redirect(target)
    response.set_cookie("django_language", lang, max_age=365 * 24 * 3600)
    return response


@admin_required
def company_settings(request):
    obj = CompanySettings.get()
    form = CompanySettingsForm(request.POST or None, request.FILES or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Settings saved."))
        return redirect("company_settings")
    return render(request, "core/settings.html", {"form": form})


@login_not_required
def healthz(request):
    """Used by the host to check the program is up (and the database reachable)."""
    from django.db import connection
    from django.http import HttpResponse
    with connection.cursor() as c:
        c.execute("SELECT 1")
    return HttpResponse("ok", content_type="text/plain")


# Everything a full backup must contain (business data + users), in a portable JSON file.
BACKUP_APPS = ["auth.user", "core", "catalogue", "stock", "purchasing", "production", "sales", "lamps"]


@admin_required
def download_backup(request):
    """Full copy of the data as JSON. Restore with: python manage.py loaddata <file> (empty database)."""
    import io
    from django.core.management import call_command
    from django.http import HttpResponse
    buf = io.StringIO()
    call_command("dumpdata", *BACKUP_APPS, natural_foreign=True, indent=1, stdout=buf)
    resp = HttpResponse(buf.getvalue(), content_type="application/json")
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    resp["Content-Disposition"] = f'attachment; filename="solarpole-sauvegarde-{stamp}.json"'
    return resp


@login_not_required
def company_logo(request):
    obj = CompanySettings.get()
    if not obj.logo_data:
        from django.http import Http404
        raise Http404
    from django.http import HttpResponse
    resp = HttpResponse(bytes(obj.logo_data), content_type=obj.logo_type or "image/png")
    resp["Cache-Control"] = "public, max-age=31536000, immutable"
    return resp


@admin_required
def company_stamp(request):
    """Only shown to administrators, on the settings page."""
    from django.http import Http404, HttpResponse
    obj = CompanySettings.get()
    if not obj.stamp_data:
        raise Http404
    resp = HttpResponse(bytes(obj.stamp_data), content_type="image/jpeg")
    resp["Cache-Control"] = "private, no-store"
    return resp


def search_q(qs, q, fields):
    if not q:
        return qs
    cond = Q()
    for f in fields:
        cond |= Q(**{f"{f}__icontains": q})
    return qs.filter(cond)


@admin_required
def activity_log(request):
    """Who created, changed or cancelled what — administrators only."""
    from django.contrib.auth import get_user_model
    from django.core.paginator import Paginator

    from .audit import TRACKED_MODELS, describe_changes, type_name
    from .models import AuditEntry, LoginLock

    qs = AuditEntry.objects.all()
    q = request.GET.get("q", "").strip()
    if q:
        qs = qs.filter(Q(object_repr__icontains=q) | Q(username__icontains=q))
    who = request.GET.get("user", "")
    if who:
        qs = qs.filter(username=who)
    action = request.GET.get("action", "")
    if action:
        qs = qs.filter(action=action)
    kind = request.GET.get("type", "")
    if kind:
        qs = qs.filter(object_type=kind)
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    for e in page:
        e.type_label = type_name(e.object_type) if e.object_type else ""
        e.rows = describe_changes(e)
    types = sorted({t.lower() for t in TRACKED_MODELS} | {"core.loginlock"}, key=lambda t: type_name(t).lower())
    return render(request, "core/activity_log.html", {
        "page": page, "q": q, "who": who, "action": action, "kind": kind,
        "actions": AuditEntry.ACTION_CHOICES,
        "types": [(t, type_name(t)) for t in types],
        "users": get_user_model().objects.order_by("username").values_list("username", flat=True),
        "locks": [lock for lock in LoginLock.objects.exclude(locked_until=None) if lock.is_locked],
    })


@admin_required
@require_POST
def unlock_login(request, pk):
    from django.shortcuts import get_object_or_404

    from . import lockout
    from .models import LoginLock
    lock = get_object_or_404(LoginLock, pk=pk)
    lockout.unlock(lock, request.user)
    messages.success(request, _("The username %(name)s can log in again.") % {"name": lock.username})
    return redirect("activity_log")
