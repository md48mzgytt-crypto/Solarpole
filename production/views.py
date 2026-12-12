from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from catalogue.models import BOMLine, BOMVersion, Item, PoleModel
from core.models import is_admin
from core.permissions import admin_required
from core.views import search_q
from stock.models import Location
from stock.services import StockError

from . import services
from .forms import (BOMHoursForm, BOMLineFormSet, CostSettingsForm, ExtraCostForm, ExtraIssueForm,
                    ProductionOrderForm)
from .models import CostSettings, FinishedPole, OrderMaterial, ProductionOrder

ZERO = Decimal("0")


def _dec(value, default=None):
    try:
        return Decimal(str(value).replace(",", ".").replace(" ", "").replace(" ", ""))
    except (InvalidOperation, TypeError):
        return default


# --- Cost settings ---------------------------------------------------------

@admin_required
def cost_settings(request):
    form = CostSettingsForm(request.POST or None, instance=CostSettings.get())
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Cost settings saved."))
        return redirect("cost_settings")
    return render(request, "simple_form.html", {
        "form": form, "title": _("Cost settings"), "back": "production_list",
        "help": _("Loaded hourly cost of each workstation (wages + social charges) and the overhead rule "
                  "(rent, electricity, machine wear, consumables). Used for standard and actual pole costs."),
    })


# --- Bill of materials -----------------------------------------------------

def _tubes_from_drawing(pole):
    """Tube bars needed per pole, from the drawing: section length / stocked tube length."""
    need = {}
    for s in pole.sections.select_related("item"):
        if s.item and s.item.tube_length_mm:
            need[s.item] = need.get(s.item, ZERO) + Decimal(s.length_mm) / Decimal(s.item.tube_length_mm)
    return {i: q.quantize(Decimal("0.001")) for i, q in need.items()}


def bom_edit(request, pk):
    pole = get_object_or_404(PoleModel, pk=pk)
    bom = pole.current_bom
    read_only = not is_admin(request.user)
    initial = [{"item": l.item, "quantity": l.quantity} for l in bom.lines.select_related("item")] if bom else []
    if request.method == "POST" and not read_only:
        hours_form = BOMHoursForm(request.POST, instance=BOMVersion(pole_model=pole))
        formset = BOMLineFormSet(request.POST)
        if hours_form.is_valid() and formset.is_valid():
            lines = {}
            for f in formset.cleaned_data:
                if f.get("item") and f.get("quantity"):
                    lines[f["item"]] = lines.get(f["item"], ZERO) + f["quantity"]
            if "fill" in request.POST:
                for item, q in _tubes_from_drawing(pole).items():
                    lines[item] = q
            if not lines:
                messages.error(request, _("Add at least one component."))
            else:
                with transaction.atomic():
                    used = bom is not None and bom.orders.exists()
                    if bom is None or used:
                        target = hours_form.save(commit=False)
                        target.pole_model = pole
                        target.version_no = (bom.version_no + 1) if bom else 1
                        target.valid_from = timezone.localdate()
                        target.save()
                    else:
                        target = bom
                        for f in BOMHoursForm.Meta.fields:
                            setattr(target, f, hours_form.cleaned_data[f])
                        target.save()
                        target.lines.all().delete()
                    for item, q in lines.items():
                        BOMLine.objects.create(bom=target, item=item, quantity=q)
                if bom is not None and used:
                    messages.success(request, _("New BOM version v%(v)s created: past production orders keep v%(old)s.")
                                     % {"v": target.version_no, "old": bom.version_no})
                elif "fill" in request.POST:
                    messages.success(request, _("Tubes from the drawing added to the bill of materials."))
                else:
                    messages.success(request, _("Bill of materials saved."))
                return redirect("bom_edit", pk=pole.pk)
    else:
        hours_form = BOMHoursForm(instance=bom or BOMVersion(pole_model=pole))
        formset = BOMLineFormSet(initial=initial)
    sc = services.standard_cost(pole)
    return render(request, "production/bom.html", {
        "pole": pole, "bom": bom, "hours_form": hours_form, "formset": formset, "sc": sc,
        "paint_plan": pole.paint_plan(), "read_only": read_only, "drawing_tubes": _tubes_from_drawing(pole),
        "versions": pole.bom_versions.all(),
    })


# --- Production orders -----------------------------------------------------

def order_list(request):
    qs = ProductionOrder.objects.select_related("pole_model")
    status = request.GET.get("status")
    if status:
        qs = qs.filter(status=status)
    q = request.GET.get("q", "").strip()
    qs = search_q(qs, q, ["number", "pole_model__code", "pole_model__name_fr"])
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    counts = dict(ProductionOrder.objects.values_list("status").annotate(n=Count("id")))
    return render(request, "production/order_list.html", {
        "page": page, "status": status, "q": q, "statuses": ProductionOrder.STATUS_CHOICES, "counts": counts,
    })


def order_new(request):
    raw = Location.objects.filter(kind=Location.RAW).first()
    fin = Location.objects.filter(kind=Location.FINISHED).first()
    initial = {"planned_start": timezone.localdate(), "source_location": raw, "output_location": fin}
    if request.GET.get("model"):
        initial["pole_model"] = request.GET["model"]
    form = ProductionOrderForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            order = services.create_order(
                pole_model=d["pole_model"], quantity=d["quantity"], user=request.user,
                source_location=d["source_location"], output_location=d["output_location"],
                planned_start=d["planned_start"], planned_end=d["planned_end"], notes=d["notes"])
        except StockError as exc:
            form.add_error(None, str(exc))
        else:
            messages.success(request, _("Production order %(n)s created.") % {"n": order.number})
            return redirect("production_detail", pk=order.pk)
    models_cost = {m.pk: services.standard_cost(m)["total"] for m in PoleModel.objects.filter(is_active=True)}
    return render(request, "production/order_form.html", {"form": form, "models_cost": models_cost})


def order_detail(request, pk):
    order = get_object_or_404(ProductionOrder.objects.select_related("pole_model", "bom", "source_location",
                                                                     "output_location"), pk=pk)
    ctx = {
        "order": order, "materials": order.materials.select_related("item"),
        "labour": order.labour.all(), "paints": order.paints.select_related("item"),
        "extras": order.extras.all(), "steps": ProductionOrder.STATUS_CHOICES[:4],
        "step_index": [v for v, _l in ProductionOrder.STATUS_CHOICES].index(order.status),
    }
    if order.status in (ProductionOrder.DRAFT, ProductionOrder.RELEASED):
        ctx["shortages"] = services.shortages(order)
        ctx["sc"] = services.standard_cost(order.pole_model, order.bom)
    if order.status == ProductionOrder.IN_PROGRESS:
        ctx["extra_issue_form"] = ExtraIssueForm()
        ctx["extra_cost_form"] = ExtraCostForm()
    if order.status == ProductionOrder.COMPLETED:
        ctx["poles"] = order.poles.prefetch_related("paint_usage")
        sc = order.std_unit_cost
        q = order.qty_produced or 1
        ctx["cost_rows"] = [
            (_("Materials"), order.cost_materials, order.cost_materials / q),
            (_("Paint"), order.cost_paint, order.cost_paint / q),
            (_("Labour"), order.cost_labour, order.cost_labour / q),
            (_("Overhead"), order.cost_overhead, order.cost_overhead / q),
            (_("Extra costs"), order.cost_extras, order.cost_extras / q),
        ]
        ctx["paint_per_pole"] = [(p, (p.actual_litres or ZERO) / q) for p in ctx["paints"]]
    return render(request, "production/order_detail.html", ctx)


@require_POST
def order_action(request, pk, action):
    order = get_object_or_404(ProductionOrder, pk=pk)
    try:
        if action == "release":
            short = services.release(order)
            if short:
                messages.warning(request, _("Order released, but %(n)s item(s) are missing in stock: buy them before starting.")
                                 % {"n": len(short)})
            else:
                messages.success(request, _("Order released: all materials are available."))
        elif action == "cancel":
            services.cancel(order)
            messages.success(request, _("Production order cancelled."))
        elif action == "start":
            quantities = {}
            for m in order.materials.all():
                v = _dec(request.POST.get(f"issue_{m.pk}"))
                if v is not None and v >= 0:
                    quantities[m.pk] = v
            services.start(order, request.user, parse_date(request.POST.get("date") or "") or None, quantities)
            messages.success(request, _("Production started: materials taken out of stock."))
        elif action == "issue":
            form = ExtraIssueForm(request.POST)
            if form.is_valid():
                services.issue_extra(order, form.cleaned_data["item"], form.cleaned_data["quantity"], request.user)
                messages.success(request, _("Additional material issued."))
        elif action == "return":
            material = get_object_or_404(OrderMaterial, pk=request.POST.get("material"), order=order)
            services.return_material(order, material, _dec(request.POST.get("quantity"), ZERO), request.user)
            messages.success(request, _("Material returned to stock."))
        elif action == "extra":
            form = ExtraCostForm(request.POST)
            if form.is_valid() and order.status == ProductionOrder.IN_PROGRESS:
                extra = form.save(commit=False)
                extra.order = order
                extra.save()
                messages.success(request, _("Extra cost added."))
        elif action == "complete":
            hours = {l.pk: _dec(request.POST.get(f"hours_{l.pk}"), l.planned_hours) for l in order.labour.all()}
            paint = {p.pk: _dec(request.POST.get(f"paint_{p.pk}"), p.planned_litres) for p in order.paints.all()}
            services.complete(
                order, request.user, qty_produced=int(request.POST.get("qty_produced") or 0),
                qty_scrapped=int(request.POST.get("qty_scrapped") or 0),
                failed_qc=int(request.POST.get("failed_qc") or 0), actual_hours=hours, paint_litres=paint,
                date=parse_date(request.POST.get("date") or "") or None)
            messages.success(request, _("Production completed: finished poles are in stock with their actual cost."))
    except (StockError, ValueError) as exc:
        messages.error(request, str(exc))
    return redirect("production_detail", pk=pk)


# --- Finished poles ----------------------------------------------------------

def pole_stock(request):
    # Only poles that passed the quality check count as sellable stock; failed ones are shown apart.
    ok = Q(qc_passed=True)
    summary = (FinishedPole.objects.filter(status=FinishedPole.IN_STOCK).values("pole_model__code", "pole_model__name_fr",
               "pole_model_id").annotate(n=Count("id", filter=ok), failed=Count("id", filter=~ok),
                                         value=Sum("unit_cost", filter=ok)).order_by("pole_model__code"))
    qs = FinishedPole.objects.select_related("pole_model", "order", "pole_import__supplier", "location").prefetch_related("paint_usage")
    status = request.GET.get("status", FinishedPole.IN_STOCK)
    if status:
        qs = qs.filter(status=status)
    model = request.GET.get("model")
    if model:
        qs = qs.filter(pole_model_id=model)
    q = request.GET.get("q", "").strip()
    qs = search_q(qs, q, ["serial_no", "order__number", "pole_import__number", "pole_import__container_ref"])
    page = Paginator(qs, 50).get_page(request.GET.get("page"))
    total = sum((s["value"] or ZERO for s in summary), ZERO)
    return render(request, "production/pole_stock.html", {
        "summary": summary, "page": page, "status": status, "model": model, "q": q, "total": total,
        "statuses": FinishedPole.STATUS_CHOICES, "models": PoleModel.objects.all(),
    })


def pole_detail(request, pk):
    pole = get_object_or_404(FinishedPole.objects.select_related("pole_model", "order", "pole_import__supplier", "location"), pk=pk)
    return render(request, "production/pole_detail.html", {"pole": pole, "usage": pole.paint_usage.select_related("item")})
