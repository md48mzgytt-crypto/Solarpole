import json

from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.core.paginator import Paginator
from django.db.models import F
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core.forms import DateRangeForm
from core.images import PhotoError, normalise
from core.models import is_admin
from core.permissions import admin_required
from core.views import items_with_stock, search_q
from stock.models import Location
from stock.services import stock_by_location, stock_card

from .design import DesignError, parse as parse_design, save as save_design
from .forms import CategoryForm, ItemForm, PoleModelForm
from .models import Category, Item, PoleModel, PolePhoto, PoleSection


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
    models = PoleModel.objects.prefetch_related("sections", "paint_coats", "bom_versions__lines__item")
    cards = [{"m": m, "design": m.design_dict()} for m in models]
    return render(request, "catalogue/pole_model_list.html", {"cards": cards, "labels": designer_labels()})


def designer_labels():
    return {
        "empty": _("Add a tube section to start the drawing"), "bracket": _("bracket"),
        "exaggerated": _("Diameters exaggerated"), "realScale": _("Real proportions"),
        "straight": _("Straight"), "conical": _("Conical"), "freeTube": _("Tube not from stock"),
        "onBasePlate": _("On base plate"), "overlap": _("overlap"), "note": _("Note"),
        "moveUp": _("Move up"), "moveDown": _("Move down"), "duplicate": _("Duplicate"), "remove": _("Remove"),
        "confirmRemove": _("Remove this section?"),
        "confirmPreset": _("Replace the current sections with this example?"),
        "paint": _("Paint"), "only": _("only"), "bothCoats": _("Paint 1 + paint 2"),
        "galvanised": _("Galvanised, no paint"), "sameAsPaint1": _("Same as paint 1"),
        "anyColour": _("Any colour"), "colourName": _("Colour name"), "ralCode": _("RAL code"),
        "finish": _("Finish"), "paintFromStock": _("Paint product from stock (optional)"),
        "joints": [[k, str(v)] for k, v in PoleSection.JOINT_CHOICES],
        "finishes": [["matt", _("Matt")], ["satin", _("Satin")], ["gloss", _("Gloss")], ["textured", _("Textured")]],
    }


def _num(v):
    return float(v) if v is not None else None


def pole_model_edit(request, pk=None):
    pole = get_object_or_404(PoleModel, pk=pk) if pk else None
    read_only = not is_admin(request.user)
    if read_only and pole is None:
        messages.error(request, _("This action is reserved for administrators."))
        return redirect("pole_model_list")
    form = PoleModelForm(request.POST or None, instance=pole)
    design = pole.design_dict() if pole else {"sections": [], "coats": []}
    if request.method == "POST" and not read_only:
        if form.is_valid():
            try:
                sections, coats = parse_design(form.cleaned_data["design_json"])
            except DesignError as exc:
                form.add_error(None, str(exc))
                design = json.loads(form.cleaned_data["design_json"] or '{"sections": [], "coats": []}')
            else:
                with transaction.atomic():
                    pole = form.save()
                    save_design(pole, sections, coats)
                messages.success(request, _("Pole model %(code)s saved.") % {"code": pole.code})
                return redirect("pole_model_edit", pk=pole.pk)
        else:
            try:
                design = json.loads(request.POST.get("design_json") or "{}") or design
            except json.JSONDecodeError:
                pass
    tubes = [{"id": i.pk, "label": f"{i.code} — {i.name}", "length_mm": i.tube_length_mm,
              "diameter_mm": _num(i.tube_diameter_mm), "top_diameter_mm": _num(i.tube_top_diameter_mm),
              "thickness_mm": _num(i.tube_thickness_mm)}
             for i in Item.objects.filter(is_active=True, tube_length_mm__isnull=False, tube_diameter_mm__isnull=False)]
    paint_qs = Item.objects.filter(is_active=True).filter(
        Q(category__code__icontains="PEINT") | Q(category__name_fr__icontains="peinture")
        | Q(category__name_en__icontains="paint") | Q(name_fr__icontains="peinture"))
    paints = [{"id": i.pk, "label": f"{i.code} — {i.name}"} for i in paint_qs]
    summary = None
    if pole:
        summary = {"height": pole.design_height_mm, "weight": pole.steel_weight_kg, "area": pole.paint_area_m2}
    return render(request, "catalogue/pole_designer.html", {
        "form": form, "pole": pole, "design": design, "tubes": tubes, "paints": paints,
        "labels": designer_labels(), "read_only": read_only, "summary": summary,
    })


def pole_photo(request, pk):
    photo = get_object_or_404(PolePhoto, pole_model_id=pk)
    response = HttpResponse(bytes(photo.data), content_type="image/jpeg")
    response["Cache-Control"] = "private, max-age=31536000, immutable"  # the address changes with each new photo
    return response


@admin_required
@require_POST
def pole_photo_upload(request, pk):
    """Photo of the pole model printed on quotes and invoices."""
    pole = get_object_or_404(PoleModel, pk=pk)
    upload = request.FILES.get("photo")
    try:
        if upload is None:
            raise PhotoError("no file")
        data, _size = normalise(upload.read())
    except PhotoError:
        messages.error(request, _("Choose a photo (JPG or PNG, 15 MB maximum)."))
    else:
        photo = PolePhoto.objects.filter(pole_model=pole).first() or PolePhoto(pole_model=pole, version=0)
        photo.data = data
        photo.version += 1
        photo.save()
        messages.success(request, _("Photo saved. It will appear on quotes and invoices."))
    return redirect("pole_model_edit", pk=pk)


@admin_required
def pole_model_copy(request, pk):
    if request.method != "POST":
        return redirect("pole_model_edit", pk=pk)
    src = get_object_or_404(PoleModel, pk=pk)
    sections = list(src.sections.all())
    coats = list(src.paint_coats.all())
    base = f"{src.code}-COPIE"
    code, n = base, 1
    while PoleModel.objects.filter(code=code).exists():
        n += 1
        code = f"{base}{n}"
    with transaction.atomic():
        src.pk = None
        src.code = code
        src.save()
        for s in sections:
            s.pk = None
            s.pole_model = src
            s.save()
        for c in coats:
            c.pk = None
            c.pole_model = src
            c.save()
    messages.success(request, _("Copy %(code)s created: change its sections and save.") % {"code": code})
    return redirect("pole_model_edit", pk=src.pk)
