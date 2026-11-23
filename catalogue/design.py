"""Validation and saving of a pole design (sections + paint coats) sent by the designer page as JSON."""
import json
import re
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils.translation import gettext as _

from .models import Item, PaintCoat, PoleSection

HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
SHAPES = {c[0] for c in PoleSection.SHAPE_CHOICES}
JOINTS = {c[0] for c in PoleSection.JOINT_CHOICES}


class DesignError(ValueError):
    pass


def _dec(value, label, lo, hi):
    try:
        d = Decimal(str(value))
    except (InvalidOperation, TypeError):
        raise DesignError(_("%(field)s: invalid number.") % {"field": label})
    if d < lo or d > hi:
        raise DesignError(_("%(field)s must be between %(lo)s and %(hi)s.") % {"field": label, "lo": lo, "hi": hi})
    return d


def parse(raw):
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        raise DesignError(_("The drawing data could not be read. Reload the page and try again."))
    sections, coats = data.get("sections") or [], data.get("coats") or []
    if not sections:
        raise DesignError(_("Add at least one tube section."))
    if len(sections) > 20:
        raise DesignError(_("A pole cannot have more than 20 sections."))
    if len(coats) > 2:
        raise DesignError(_("A pole has at most two paint coats."))
    item_ids = {s.get("item") for s in sections} | {c.get("item") for c in coats}
    items = {i.pk: i for i in Item.objects.filter(pk__in=[x for x in item_ids if x])}

    clean_sections = []
    for n, s in enumerate(sections, start=1):
        lbl = lambda f: _("Section %(n)s — %(f)s") % {"n": n, "f": f}  # noqa: E731
        shape = s.get("shape") if s.get("shape") in SHAPES else PoleSection.STRAIGHT
        length = int(_dec(s.get("length_mm"), lbl(_("length")), 1, 30000))
        bottom = _dec(s.get("bottom_diameter_mm"), lbl(_("bottom diameter")), 10, 2000)
        top = bottom if shape == PoleSection.STRAIGHT else _dec(s.get("top_diameter_mm"), lbl(_("top diameter")), 10, 2000)
        thick = _dec(s.get("thickness_mm"), lbl(_("thickness")), Decimal("0.5"), 50)
        if thick * 2 >= min(bottom, top):
            raise DesignError(lbl(_("the wall is too thick for this diameter.")))
        joint = s.get("joint") if n > 1 and s.get("joint") in JOINTS else PoleSection.WELDED
        overlap = int(_dec(s.get("overlap_mm") or 0, lbl(_("overlap")), 0, length)) if joint == PoleSection.SLIP else 0
        visible = int(s.get("visible_coat") or 0)
        clean_sections.append(dict(
            position=n, shape=shape, item=items.get(s.get("item")), length_mm=length,
            bottom_diameter_mm=bottom, top_diameter_mm=top, thickness_mm=thick, joint=joint,
            overlap_mm=overlap, visible_coat=visible if visible in (0, 1, 2) and len(coats) == 2 else 0,
            note=str(s.get("note") or "")[:200],
        ))

    clean_coats = []
    for n, c in enumerate(coats, start=1):
        hexv = str(c.get("color_hex") or "")
        if not HEX_RE.match(hexv):
            raise DesignError(_("Paint %(n)s: choose a colour.") % {"n": n})
        clean_coats.append(dict(
            position=n, color_hex=hexv.upper(), color_name=str(c.get("color_name") or "")[:60],
            ral_code=str(c.get("ral_code") or "")[:12], finish=str(c.get("finish") or "")[:20],
            item=items.get(c.get("item")),
            coverage_m2_per_l=_dec(c.get("coverage_m2_per_l") or 8, _("Paint %(n)s — coverage") % {"n": n}, Decimal("0.1"), 100),
        ))
    return clean_sections, clean_coats


@transaction.atomic
def save(pole_model, sections, coats):
    pole_model.sections.all().delete()
    pole_model.paint_coats.all().delete()
    for s in sections:
        PoleSection.objects.create(pole_model=pole_model, **s)
    for c in coats:
        PaintCoat.objects.create(pole_model=pole_model, **c)
    pole_model.height_m = Decimal(pole_model.design_height_mm) / 1000
    pole_model.save(update_fields=["height_m"])
