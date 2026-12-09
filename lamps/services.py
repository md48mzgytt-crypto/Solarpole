"""Loading the RoadSmart ranges and storing lamp photos (resized, kept in the database)."""
import io
import urllib.request

from django.db import transaction
from PIL import Image, UnidentifiedImageError

from .models import LampPhoto, LampSeries, LampVariant
from .roadsmart import SERIES

MAX_SIDE = 1600
MAX_UPLOAD = 15 * 1024 * 1024
USER_AGENT = "Mozilla/5.0 (compatible; SolarPole catalogue)"


class PhotoError(Exception):
    pass


@transaction.atomic
def load_catalogue(data=SERIES):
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
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed manufacturer addresses)
        return resp.read(MAX_UPLOAD + 1)


def fetch_manufacturer_photos(series, data=SERIES, download=_download):
    """Downloads the manufacturer's gallery photos for this series that are not stored yet.
    Returns (added, failed)."""
    urls = next((s.get("photos", []) for s in data if s["code"] == series.code), [])
    have = set(series.photos.values_list("source_url", flat=True))
    added = failed = 0
    for url in urls:
        if url in have:
            continue
        try:
            add_photo(series, download(url), caption=series.name, source_url=url)
            added += 1
        except Exception:  # network error, refused, not an image: keep going with the others
            failed += 1
    return added, failed
