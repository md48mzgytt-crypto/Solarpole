"""Uploaded pictures: checked, reduced and turned into JPEG before they are stored in the database."""
import io

from PIL import Image, UnidentifiedImageError

MAX_SIDE = 1600
MAX_UPLOAD = 15 * 1024 * 1024


class PhotoError(Exception):
    pass


def normalise(raw, max_side=MAX_SIDE, whiten=False):
    """Any common image (JPEG, PNG, WebP; HEIC is not supported) -> (JPEG bytes, (width, height)).
    `whiten` turns the almost white paper of a scan into pure white."""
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
    img.thumbnail((max_side, max_side))
    if whiten:
        img = img.point(lambda v: min(255, round(v * 255 / 235)))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=82, optimize=True, progressive=True)
    return out.getvalue(), img.size
