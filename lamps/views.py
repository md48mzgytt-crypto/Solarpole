from django.contrib import messages
from django.db import transaction
from django.db.models import Prefetch
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core.permissions import admin_required

from . import services
from .forms import LampSeriesForm, PhotoUploadForm, VariantFormSet
from .models import LampPhoto, LampSeries
from .roadsmart import SERIES as ROADSMART


def lamp_catalogue(request):
    services.ensure_catalogue()
    kind = request.GET.get("type", "")
    show = request.GET.get("show", "sold")
    qs = LampSeries.objects.prefetch_related("variants", Prefetch(
        "photos", queryset=LampPhoto.objects.filter(is_hidden=False).defer("data").order_by("position", "id")))
    if show == "sold":
        qs = qs.filter(is_active=True)
    if kind:
        qs = qs.filter(architecture=kind)
    groups = []
    for value, label in LampSeries.ARCHITECTURE_CHOICES:
        items = [s for s in qs if s.architecture == value]
        if items:
            groups.append({"value": value, "label": label, "help": LampSeries.ARCHITECTURE_HELP[value],
                           "series": items})
    missing = {s["code"] for s in ROADSMART} - set(LampSeries.objects.values_list("code", flat=True))
    no_photos = services.series_missing_photos().count()
    if no_photos:
        # Fetch the manufacturer's real photos by itself the first time the catalogue is opened.
        services.start_photo_download(auto=True)
    return render(request, "lamps/catalogue.html", {
        "groups": groups, "kind": kind, "show": show, "types": LampSeries.ARCHITECTURE_CHOICES,
        "missing_count": len(missing), "no_photos": no_photos, "fetching": services.fetch_is_running(),
    })


def lamp_detail(request, pk):
    series = get_object_or_404(LampSeries, pk=pk)
    variants = list(series.variants.select_related("item"))
    for v in variants:
        v.stock = v.item.stock_qty() if v.item else None
    photos = list(series.visible_photos.defer("data").select_related("variant"))
    return render(request, "lamps/detail.html", {
        "series": series, "variants": variants, "photos": photos,
        "poles": series.pole_models.filter(is_active=True),
        "can_fetch": any(s["code"] == series.code and s.get("photos") for s in ROADSMART),
    })


def lamp_photo(request, pk):
    photo = get_object_or_404(LampPhoto, pk=pk)
    resp = HttpResponse(bytes(photo.data), content_type=photo.content_type)
    resp["Cache-Control"] = "private, max-age=31536000, immutable"
    return resp


@admin_required
def lamp_edit(request, pk=None):
    series = get_object_or_404(LampSeries, pk=pk) if pk else None
    form = LampSeriesForm(request.POST or None, instance=series)
    formset = VariantFormSet(request.POST or None, instance=series or LampSeries())
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            series = form.save()
            formset.instance = series
            formset.save()
        messages.success(request, _("Lamp saved."))
        return redirect("lamp_detail", pk=series.pk)
    return render(request, "lamps/form.html", {"form": form, "formset": formset, "series": series})


@admin_required
def lamp_photos(request, pk):
    series = get_object_or_404(LampSeries, pk=pk)
    form = PhotoUploadForm(request.POST or None)
    if request.method == "POST":
        if "upload" in request.POST:
            files = request.FILES.getlist("photos")
            added, refused = 0, 0
            caption = request.POST.get("caption", "")
            for f in files:
                try:
                    services.add_photo(series, f.read(), caption=caption or series.name)
                    added += 1
                except services.PhotoError:
                    refused += 1
            if added:
                messages.success(request, _("%(n)s photo(s) added.") % {"n": added})
            if refused:
                messages.error(request, _("%(n)s file(s) could not be read as a picture (use JPEG, PNG or WebP).")
                               % {"n": refused})
            if not files:
                messages.error(request, _("Choose at least one photo."))
        else:
            photo = get_object_or_404(LampPhoto, pk=request.POST.get("photo"), series=series)
            if "toggle" in request.POST:
                photo.is_hidden = not photo.is_hidden
                photo.save(update_fields=["is_hidden"])
            elif "first" in request.POST:
                first = series.photos.order_by("position").first()
                photo.position = (first.position - 10) if first else 0
                photo.save(update_fields=["position"])
            elif "caption" in request.POST:
                photo.caption = request.POST.get("caption", "")[:200]
                photo.save(update_fields=["caption"])
        return redirect("lamp_photos", pk=pk)
    return render(request, "lamps/photos.html", {
        "series": series, "form": form, "photos": series.photos.defer("data").order_by("position", "id"),
    })


@admin_required
@require_POST
def lamp_load_catalogue(request):
    n_series, n_variants = services.load_catalogue()
    messages.success(request, _("RoadSmart catalogue loaded: %(s)s new series, %(v)s new configurations.")
                     % {"s": n_series, "v": n_variants})
    return redirect("lamp_catalogue")


@admin_required
@require_POST
def lamp_fetch_all_photos(request):
    if services.start_photo_download():
        messages.info(request, _("Downloading the manufacturer's photos. Refresh the page in a minute or two."))
    else:
        messages.info(request, _("The photos are already being downloaded. Refresh the page in a minute."))
    return redirect("lamp_catalogue")


@admin_required
@require_POST
def lamp_fetch_photos(request, pk):
    series = get_object_or_404(LampSeries, pk=pk)
    added, failed = services.fetch_manufacturer_photos(series)
    if added:
        messages.success(request, _("%(n)s photo(s) downloaded from the manufacturer's website.") % {"n": added})
    if failed:
        messages.error(request, _("%(n)s photo(s) could not be downloaded. Check the internet connection or add them by hand.")
                       % {"n": failed})
    if not added and not failed:
        messages.info(request, _("All the manufacturer's photos are already here."))
    return redirect("lamp_detail", pk=pk)
