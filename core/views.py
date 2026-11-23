from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.db.models import DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import redirect, render
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from catalogue.models import Item
from purchasing.models import PurchaseOrder, Receipt, SupplierInvoice, SupplierPayment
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

    return render(request, "dashboard.html", {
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
    response = redirect(request.POST.get("next") or "dashboard")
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


def search_q(qs, q, fields):
    if not q:
        return qs
    cond = Q()
    for f in fields:
        cond |= Q(**{f"{f}__icontains": q})
    return qs.filter(cond)
