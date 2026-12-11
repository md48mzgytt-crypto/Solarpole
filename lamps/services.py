"""Loading the RoadSmart ranges and storing lamp photos (resized, kept in the database)."""
import io
import logging
import threading
import urllib.request

from django.conf import settings
from django.core.cache import cache
from django.db import close_old_connections, connection, transaction
from PIL import Image, UnidentifiedImageError

from .models import LampPhoto, LampSeries, LampVariant
from .roadsmart import SERIES

MAX_SIDE = 1600
MAX_UPLOAD = 15 * 1024 * 1024
# A usual browser identity and the manufacturer's own site as referrer: some image servers refuse other requests.
USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) "
              "Version/18.0 Safari/605.1.15")
REFERER = "https://www.roadsmartsolar.com/"
FETCH_RUNNING_KEY = "lamps:photo-fetch-running"
AUTO_FETCH_KEY = "lamps:photo-auto-fetch"
log = logging.getLogger(__name__)


class PhotoError(Exception):
    pass


LAMP_CATEGORY = "LAMP"
ARCH_FR = {"all_in_one": "tout-en-un", "all_in_two": "tout-en-deux", "split": "séparé"}
ARCH_EN = {"all_in_one": "all-in-one", "all_in_two": "all-in-two", "split": "split"}


def ensure_catalogue():
    """The RoadSmart catalogue is always there: loaded the first time it is needed, then every lamp
    configuration has a stock item so it can be sold."""
    if not LampSeries.objects.exists():
        load_catalogue()
    else:
        ensure_lamp_items()


def ensure_lamp_items():
    """Makes every lamp configuration of the catalogue sellable: each one gets a stock item (created if
    needed, or an existing item with the same code is linked). Never changes existing items.
    Returns the number of configurations linked."""
    from catalogue.models import Category, Item

    todo = list(LampVariant.objects.filter(item__isnull=True).select_related("series"))
    if not todo:
        return 0
    cat, _ = Category.objects.get_or_create(
        code=LAMP_CATEGORY, defaults={"name_fr": "Lampadaires solaires", "name_en": "Solar street lights"})
    linked = 0
    with transaction.atomic():
        for v in todo:
            code = v.model_code[:30]
            power = f" {v.led_power_w} W" if v.led_power_w else ""
            lumens = f" {v.lumens} lm" if v.lumens else ""
            arch = v.series.architecture
            item, _ = Item.objects.get_or_create(code=code, defaults={
                "category": cat,
                "name_fr": f"Lampadaire {v.series.brand} {v.model_code} {ARCH_FR.get(arch, '')}{power}{lumens}".strip(),
                "name_en": f"{v.series.brand} {v.model_code} {ARCH_EN.get(arch, '')} solar street light"
                           f"{power}{lumens}".strip(),
            })
            v.item = item
            v.save(update_fields=["item"])
            linked += 1
    return linked


def load_catalogue(data=SERIES):
    result = _load_catalogue(data)
    ensure_lamp_items()
    return result


@transaction.atomic
def _load_catalogue(data=SERIES):
    """Creates the series and configurations that are missing. Never changes or removes what exists,
    so prices, links and edits made in the program are kept. Returns (series created, configurations created)."""
    n_series = n_variants = 0
    for s in data:
        fields = {k: v for k, v in s.items() if k not in ("code", "variants", "photos")}
        series, created = LampSeries.objects.get_or_create(code=s["code"], defaults=fields)
        n_series += created
        for pos, (code, watts, lumens, panel, wh, height, pole_mm, autonomy) in enumerate(s["variants"], start=1):
            _v, vcreated = LampVariant.objects.get_or_create(model_code=code, defaults={
                "series": series, "led_power_w": watts, "lumens": lumens, "panel": panel, "battery_wh": wh,
                "mounting_height": height, "pole_top_mm": pole_mm, "autonomy": autonomy, "sort_order": pos * 10,
            })
            n_variants += vcreated
    return n_series, n_variants


def _normalise(raw):
    """Any common image (JPEG, PNG, WebP, HEIC is not supported) -> JPEG, longest side <= 1600 px."""
    if len(raw) > MAX_UPLOAD:
        raise PhotoError("too large")
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise PhotoError("not an image") from exc
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        img = bg
    else:
        img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82, optimize=True, progressive=True)
    return out.getvalue(), img.size


def add_photo(series, raw, *, caption="", source_url="", variant=None):
    data, (w, h) = _normalise(raw)
    last = series.photos.order_by("-position").first()
    return LampPhoto.objects.create(series=series, variant=variant, data=data, content_type="image/jpeg",
                                    width=w, height=h, caption=caption[:200], source_url=source_url,
                                    position=(last.position + 10) if last else 10)


def _download(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Referer": REFERER,
                                               "Accept": "image/webp,image/png,image/jpeg,image/*;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed manufacturer addresses)
        return resp.read(MAX_UPLOAD + 1)


def manufacturer_photo_urls(series, data=SERIES):
    return next((s.get("photos", []) for s in data if s["code"] == series.code), [])


def fetch_manufacturer_photos(series, data=SERIES, download=None):
    """Downloads the manufacturer's gallery photos for this series that are not stored yet.
    Returns (added, failed)."""
    download = download or _download
    urls = manufacturer_photo_urls(series, data)
    added = failed = 0
    for url in urls:
        with transaction.atomic():
            # Lock the series so two downloads running at the same time never store the same photo twice.
            LampSeries.objects.select_for_update().filter(pk=series.pk).first()
            if series.photos.filter(source_url=url).exists():
                continue
            try:
                add_photo(series, download(url), caption=series.name, source_url=url)
                added += 1
            except Exception as exc:  # network error, refused, not an image: keep going with the others
                log.warning("Could not download lamp photo %s: %s", url, exc)
                failed += 1
    return added, failed


def series_missing_photos(data=SERIES):
    """Series that have manufacturer photos available but none stored yet."""
    codes = [s["code"] for s in data if s.get("photos")]
    return LampSeries.objects.filter(code__in=codes, photos__isnull=True)


def fetch_all_manufacturer_photos(data=SERIES, download=None):
    added = failed = 0
    for series in LampSeries.objects.filter(code__in=[s["code"] for s in data if s.get("photos")]):
        a, f = fetch_manufacturer_photos(series, data, download)
        added, failed = added + a, failed + f
    return added, failed


def run_in_background(fn):
    """Runs fn in a separate thread so the page answers at once (the server stops slow pages after 60 s)."""

    def target():
        close_old_connections()
        try:
            fn()
        finally:
            connection.close()

    threading.Thread(target=target, daemon=True).start()


def fetch_is_running():
    return bool(cache.get(FETCH_RUNNING_KEY))


def start_photo_download(auto=False):
    """Starts downloading every missing manufacturer photo in the background.
    auto=True (opening the catalogue) tries at most once every 6 hours. Returns True if a download started."""
    if auto and not getattr(settings, "LAMP_PHOTO_AUTO_FETCH", True):
        return False
    if auto and not cache.add(AUTO_FETCH_KEY, 1, timeout=6 * 3600):
        return False
    if not cache.add(FETCH_RUNNING_KEY, 1, timeout=15 * 60):
        return False  # already running

    def job():
        try:
            added, failed = fetch_all_manufacturer_photos()
            log.info("Lamp photos: %s downloaded, %s failed", added, failed)
        finally:
            cache.delete(FETCH_RUNNING_KEY)

    run_in_background(job)
    return True
