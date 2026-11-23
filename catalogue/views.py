from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import F
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _

from core.forms import DateRangeForm
from core.permissions import admin_required
from core.views import items_with_stock, search_q
from stock.models import Location
from stock.services import stock_by_location, stock_card

from .forms import CategoryForm, ItemForm
from .models import Category, Item, PoleModel


def item_list(request):
    qs = items_with_stock().select_related("category").order_by("code")
    q = request.GET.get("q", "").strip()
    qs = search_q(qs, q, ["code", "name_fr", "name_en"])
    cat = request.GET.get("category")
    if cat:
        qs = qs.filter(category_id=cat)
    show = request.GET.get("show", "active")
    if show == "active":
        qs = qs.filter(is_active=True)
    elif show == "low":
        qs = qs.filter(is_active=True, min_stock__gt=0, stock__lt=F("min_stock"))
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "catalogue/item_list.html", {
        "page": page, "q": q, "categories": Category.objects.all(), "cat": cat, "show": show,
    })


@admin_required
def item_edit(request, pk=None):
    item = get_object_or_404(Item, pk=pk) if pk else None
    form = ItemForm(request.POST or None, instance=item)
    if request.method == "POST" and form.is_valid():
        item = form.save()
        messages.success(request, _("Item %(code)s saved.") % {"code": item.code})
        return redirect("item_detail", pk=item.pk)
    return render(request, "catalogue/item_form.html", {"form": form, "item": item})


def item_detail(request, pk):
    item = get_object_or_404(Item.objects.select_related("category", "default_supplier", "default_location"), pk=pk)
    range_form = DateRangeForm(request.GET or None)
    date_from = date_to = None
    if range_form.is_valid():
        date_from = range_form.cleaned_data["date_from"]
        date_to = range_form.cleaned_data["date_to"]
    loc_id = request.GET.get("location")
    location = Location.objects.filter(pk=loc_id).first() if loc_id else None
    opening, rows = stock_card(item, location, date_from, date_to)
    return render(request, "catalogue/item_detail.html", {
        "item": item, "by_location": stock_by_location(item), "opening": opening,
        "rows": list(reversed(rows)), "range_form": range_form, "locations": Location.objects.all(),
        "location": location, "total_qty": item.stock_qty(),
    })


def category_list(request):
    return render(request, "catalogue/category_list.html", {"categories": Category.objects.all()})


@admin_required
def category_edit(request, pk=None):
    obj = get_object_or_404(Category, pk=pk) if pk else None
    form = CategoryForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Category saved."))
        return redirect("category_list")
    return render(request, "simple_form.html", {
        "form": form, "title": _("Category"), "back": "category_list",
    })


def pole_model_list(request):
    models = PoleModel.objects.prefetch_related("bom_versions__lines__item")
    return render(request, "catalogue/pole_model_list.html", {"models": models})
