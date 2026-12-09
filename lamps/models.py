"""
Lamp catalogue: the solar street-light models the company sells (e.g. RoadSmart), with a full
product page per series: photos, description, features, applications and a configuration table.

A series (e.g. "Solar Star Light II") has several configurations (ST2-60, ST2-100…). A configuration
can be linked to the stocked item that represents it, so the page shows the quantity in stock.
Photos are stored in the database (like the company logo) so they survive redeploys.
"""
from django.db import models
from django.utils.translation import get_language, gettext_lazy as _

from catalogue.models import Item, PoleModel


def _lang_en():
    return (get_language() or "fr").startswith("en")


class LampSeries(models.Model):
    ALL_IN_ONE = "all_in_one"
    ALL_IN_TWO = "all_in_two"
    SPLIT = "split"
    ARCHITECTURE_CHOICES = [
        (ALL_IN_ONE, _("All in one")),
        (ALL_IN_TWO, _("All in two")),
        (SPLIT, _("Split (all in three)")),
    ]
    ARCHITECTURE_HELP = {
        ALL_IN_ONE: _("Panel, battery, controller and LED in a single unit on top of the pole."),
        ALL_IN_TWO: _("Solar panel on its own bracket; battery and controller inside the lamp body."),
        SPLIT: _("Panel, battery and lamp are three separate parts, linked by cable."),
    }

    code = models.CharField(_("code"), max_length=30, unique=True)
    name = models.CharField(_("name"), max_length=120)
    brand = models.CharField(_("brand"), max_length=60, default="RoadSmart")
    architecture = models.CharField(_("type"), max_length=12, choices=ARCHITECTURE_CHOICES, default=ALL_IN_ONE)
    summary_fr = models.TextField(_("description (French)"), blank=True)
    summary_en = models.TextField(_("description (English)"), blank=True)
    features_fr = models.TextField(_("key features (French), one per line"), blank=True)
    features_en = models.TextField(_("key features (English), one per line"), blank=True)
    applications_fr = models.TextField(_("applications (French), one per line"), blank=True)
    applications_en = models.TextField(_("applications (English), one per line"), blank=True)
    common_specs_fr = models.TextField(_("specifications for all configurations (French), one 'label: value' per line"),
                                       blank=True)
    common_specs_en = models.TextField(_("specifications for all configurations (English), one 'label: value' per line"),
                                       blank=True)
    source_url = models.URLField(_("manufacturer page"), blank=True)
    pole_models = models.ManyToManyField(PoleModel, verbose_name=_("recommended pole models"), blank=True,
                                         related_name="lamp_series")
    sort_order = models.PositiveIntegerField(_("order"), default=0)
    is_active = models.BooleanField(_("sold by us"), default=True)
    notes = models.TextField(_("internal notes"), blank=True)

    class Meta:
        verbose_name = _("lamp series")
        verbose_name_plural = _("lamp series")
        ordering = ["sort_order", "code"]

    def __str__(self):
        return f"{self.brand} {self.name}"

    def _pick(self, field):
        en = getattr(self, f"{field}_en")
        return en if _lang_en() and en else getattr(self, f"{field}_fr")

    @staticmethod
    def _lines(text):
        return [line.strip(" -•\t") for line in (text or "").splitlines() if line.strip(" -•\t")]

    @property
    def summary(self):
        return self._pick("summary")

    @property
    def features(self):
        return self._lines(self._pick("features"))

    @property
    def applications(self):
        return self._lines(self._pick("applications"))

    @property
    def common_specs(self):
        out = []
        for line in self._lines(self._pick("common_specs")):
            label, _sep, value = line.partition(":")
            out.append((label.strip(), value.strip()))
        return out

    @property
    def architecture_help(self):
        return self.ARCHITECTURE_HELP.get(self.architecture, "")

    @property
    def cover(self):
        return self.visible_photos.first()

    @property
    def visible_photos(self):
        return self.photos.filter(is_hidden=False).order_by("position", "id")

    @property
    def lumen_range(self):
        values = [v.lumens for v in self.variants.all() if v.lumens]
        if not values:
            return ""
        lo, hi = min(values), max(values)
        return f"{lo:,}".replace(",", " ") + ("" if lo == hi else " – " + f"{hi:,}".replace(",", " ")) + " lm"


class LampVariant(models.Model):
    series = models.ForeignKey(LampSeries, on_delete=models.CASCADE, related_name="variants")
    model_code = models.CharField(_("model"), max_length=40, unique=True)
    led_power_w = models.PositiveIntegerField(_("lamp power (W)"), null=True, blank=True)
    lumens = models.PositiveIntegerField(_("luminous flux (lm)"), null=True, blank=True)
    panel = models.CharField(_("solar panel"), max_length=40, blank=True, help_text=_("e.g. 120 W / 18 V"))
    battery_wh = models.PositiveIntegerField(_("battery (Wh)"), null=True, blank=True)
    battery_type = models.CharField(_("battery type"), max_length=30, default="LiFePO4", blank=True)
    mounting_height = models.CharField(_("mounting height"), max_length=30, blank=True, help_text=_("e.g. 8–10 m"))
    pole_top_mm = models.PositiveIntegerField(_("pole top diameter (mm)"), null=True, blank=True)
    autonomy = models.CharField(_("autonomy (rainy days)"), max_length=40, blank=True, help_text=_("e.g. 5–7"))
    item = models.ForeignKey(Item, verbose_name=_("stock item"), on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="lamp_variants",
                             help_text=_("The item used in stock, purchases and sales for this lamp."))
    sort_order = models.PositiveIntegerField(_("order"), default=0)

    class Meta:
        verbose_name = _("lamp configuration")
        verbose_name_plural = _("lamp configurations")
        ordering = ["series", "sort_order", "model_code"]

    def __str__(self):
        return self.model_code


class LampPhoto(models.Model):
    series = models.ForeignKey(LampSeries, on_delete=models.CASCADE, related_name="photos")
    variant = models.ForeignKey(LampVariant, verbose_name=_("configuration"), on_delete=models.SET_NULL,
                                null=True, blank=True, related_name="photos")
    data = models.BinaryField(editable=False)
    content_type = models.CharField(max_length=50, default="image/jpeg", editable=False)
    width = models.PositiveIntegerField(default=0, editable=False)
    height = models.PositiveIntegerField(default=0, editable=False)
    caption = models.CharField(_("caption"), max_length=200, blank=True)
    source_url = models.URLField(_("source"), blank=True, max_length=500)
    position = models.PositiveIntegerField(_("order"), default=0)
    is_hidden = models.BooleanField(_("hidden"), default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _("lamp photo")
        verbose_name_plural = _("lamp photos")
        ordering = ["position", "id"]
