"""Template helpers: FCFA amounts, quantities, form field rendering."""
from decimal import Decimal, InvalidOperation

from django import template
from django.forms import CheckboxInput, Select, SelectMultiple
from django.utils.translation import get_language

register = template.Library()

NBSP = " "


def _group(int_str):
    neg = int_str.startswith("-")
    digits = int_str.lstrip("-")
    parts = []
    while len(digits) > 3:
        parts.insert(0, digits[-3:])
        digits = digits[:-3]
    parts.insert(0, digits)
    return ("-" if neg else "") + NBSP.join(parts)


def _to_decimal(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


@register.filter
def fcfa(value):
    """1250000 -> '1 250 000' (FCFA have no decimals)."""
    d = _to_decimal(value)
    if d is None:
        return "—"
    return _group(str(int(d.quantize(Decimal("1")))))


@register.filter
def qty(value):
    """Quantity without useless trailing zeros: 12.500 -> 12,5 (FR) / 12.5 (EN)."""
    d = _to_decimal(value)
    if d is None:
        return "—"
    d = d.quantize(Decimal("0.001")).normalize()
    sign, digits, exp = d.as_tuple()
    text = format(d, "f")
    if "." in text:
        int_part, dec_part = text.split(".")
    else:
        int_part, dec_part = text, ""
    sep = "," if (get_language() or "fr").startswith("fr") else "."
    out = _group(int_part)
    return f"{out}{sep}{dec_part}" if dec_part else out


@register.filter
def add_class(field, css):
    return field.as_widget(attrs={"class": css})


@register.inclusion_tag("partials/field.html")
def field(bound_field, col="col-md-6"):
    widget = bound_field.field.widget
    if isinstance(widget, CheckboxInput):
        kind = "check"
    elif isinstance(widget, (Select, SelectMultiple)):
        kind = "select"
    else:
        kind = "input"
    return {"f": bound_field, "kind": kind, "col": col}


@register.simple_tag
def widget_with_class(bound_field, css):
    attrs = {"class": css}
    if bound_field.errors:
        attrs["class"] += " is-invalid"
    return bound_field.as_widget(attrs=attrs)
