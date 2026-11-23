from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _

from core.models import DocumentSequence
from core.permissions import admin_required
from core.views import search_q

from .forms import InventoryCountForm, InventoryLineFormSet, LocationForm, MovementForm
from .models import InventoryCount, Location, MovementKind, StockMovement
from .services import StockError, adjust, post_in, post_out, prepare_inventory, transfer, validate_inventory

ZERO = Decimal("0")


def stock_by_location_view(request):
    locations = Location.objects.filter(is_active=True)
    loc_id = request.GET.get("location") or (locations.first().pk if locations.exists() else None)
    location = Location.objects.filter(pk=loc_id).first() if loc_id else None
    rows, total = [], ZERO
    if location:
        data = (StockMovement.objects.filter(location=location).values("item").annotate(qty=Sum("quantity"))
                .exclude(qty=0))
        from catalogue.models import Item
        items = {i.pk: i for i in Item.objects.filter(pk__in=[d["item"] for d in data]).select_related("category")}
        for d in data:
            item = items[d["item"]]
            value = d["qty"] * item.avg_cost
            total += value
            rows.append((item, d["qty"], value))
        rows.sort(key=lambda r: r[0].code)
    return render(request, "stock/by_location.html", {
        "locations": locations, "location": location, "rows": rows, "total": total,
    })


def movement_list(request):
    qs = StockMovement.objects.select_related("item", "location", "user")
    q = request.GET.get("q", "").strip()
    qs = search_q(qs, q, ["item__code", "item__name_fr", "reference", "lot", "serial_no", "note"])
    kind = request.GET.get("kind")
    if kind:
        qs = qs.filter(kind=kind)
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    return render(request, "stock/movement_list.html", {
        "page": page, "q": q, "kind": kind, "kinds": MovementKind.choices,
    })


def movement_new(request):
    initial = {"date": timezone.localdate()}
    if request.GET.get("item"):
        initial["item"] = request.GET["item"]
    form = MovementForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        common = {"item": d["item"], "user": request.user, "date": d["date"], "note": d["note"]}
        try:
            action = d["action"]
            if action == MovementForm.OPENING:
                post_in(location=d["location"], quantity=d["quantity"], kind=MovementKind.OPENING,
                        unit_cost=d["unit_cost"], lot=d["lot"], **common)
            elif action == MovementForm.ADJ_IN:
                adjust(location=d["location"], difference=d["quantity"], **common)
            elif action == MovementForm.ADJ_OUT:
                adjust(location=d["location"], difference=-d["quantity"], **common)
            elif action == MovementForm.SCRAP:
                post_out(location=d["location"], quantity=d["quantity"], kind=MovementKind.SCRAP,
                         lot=d["lot"], **common)
            elif action == MovementForm.TRANSFER:
                transfer(from_location=d["location"], to_location=d["to_location"], quantity=d["quantity"],
                         **common)
        except StockError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, _("Movement recorded."))
            if request.POST.get("again"):
                return redirect("movement_new")
            return redirect("item_detail", pk=d["item"].pk)
    return render(request, "stock/movement_form.html", {"form": form})


def location_list(request):
    return render(request, "stock/location_list.html", {"locations": Location.objects.all()})


@admin_required
def location_edit(request, pk=None):
    obj = get_object_or_404(Location, pk=pk) if pk else None
    form = LocationForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Location saved."))
        return redirect("location_list")
    return render(request, "simple_form.html", {"form": form, "title": _("Location"), "back": "location_list"})


# --- Inventory counts -----------------------------------------------------

def inventory_list(request):
    return render(request, "stock/inventory_list.html", {
        "counts": InventoryCount.objects.select_related("location", "created_by"),
    })


def inventory_new(request):
    form = InventoryCountForm(request.POST or None, initial={"date": timezone.localdate()})
    if request.method == "POST" and form.is_valid():
        count = form.save(commit=False)
        count.number = DocumentSequence.next_number("INV", count.date)
        count.created_by = request.user
        count.save()
        prepare_inventory(count)
        messages.success(request, _("Count sheet %(n)s prepared.") % {"n": count.number})
        return redirect("inventory_detail", pk=count.pk)
    return render(request, "simple_form.html", {
        "form": form, "title": _("New inventory count"), "back": "inventory_list",
        "help": _("The sheet lists every active item with its current system quantity in the chosen location."),
    })


def inventory_detail(request, pk):
    count = get_object_or_404(InventoryCount.objects.select_related("location"), pk=pk)
    editable = count.status == InventoryCount.DRAFT
    formset = InventoryLineFormSet(request.POST or None, instance=count,
                                   queryset=count.lines.select_related("item"))
    if request.method == "POST" and editable:
        if formset.is_valid():
            formset.save()
            if "validate" in request.POST:
                from core.models import is_admin
                if not is_admin(request.user):
                    messages.error(request, _("Only an administrator can validate an inventory."))
                    return redirect("inventory_detail", pk=pk)
                try:
                    validate_inventory(count, request.user)
                except StockError as exc:
                    messages.error(request, str(exc))
                else:
                    messages.success(request, _("Inventory validated; differences posted as adjustments."))
            else:
                messages.success(request, _("Counted quantities saved."))
            return redirect("inventory_detail", pk=pk)
    return render(request, "stock/inventory_detail.html", {
        "count": count, "formset": formset, "editable": editable,
    })


def inventory_print(request, pk):
    count = get_object_or_404(InventoryCount.objects.select_related("location"), pk=pk)
    return render(request, "stock/inventory_print.html", {"count": count, "lines": count.lines.select_related("item")})
