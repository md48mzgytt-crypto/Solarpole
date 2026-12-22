from decimal import Decimal

from django.db import models
from django.utils.translation import gettext_lazy as _

from core.models import BilingualNameMixin


class Unit(models.TextChoices):
    PIECE = "pc", _("piece")
    METRE = "m", _("metre")
    KG = "kg", _("kilogram")
    LITRE = "L", _("litre")
    SET = "set", _("set")


class Category(BilingualNameMixin):
    code = models.CharField(_("code"), max_length=20, unique=True)
    sort_order = models.PositiveIntegerField(_("order"), default=0)

    class Meta:
        verbose_name = _("category")
        verbose_name_plural = _("categories")
        ordering = ["sort_order", "code"]


class Item(BilingualNameMixin):
    """A raw material, component or consumable held in stock."""

    code = models.CharField(_("code"), max_length=30, unique=True)
    category = models.ForeignKey(Category, verbose_name=_("category"), on_delete=models.PROTECT, related_name="items")
    unit = models.CharField(_("unit"), max_length=5, choices=Unit.choices, default=Unit.PIECE)
    min_stock = models.DecimalField(_("minimum stock"), max_digits=12, decimal_places=3, default=0)
    reorder_qty = models.DecimalField(_("reorder quantity"), max_digits=12, decimal_places=3, default=0)
    avg_cost = models.DecimalField(
        _("weighted average cost (CMUP)"), max_digits=16, decimal_places=4, default=0,
        help_text=_("Updated automatically at each receipt."),
    )
    default_supplier = models.ForeignKey(
        "purchasing.Supplier", verbose_name=_("default supplier"), on_delete=models.SET_NULL,
        null=True, blank=True, related_name="+",
    )
    default_location = models.ForeignKey(
        "stock.Location", verbose_name=_("default location"), on_delete=models.SET_NULL,
        null=True, blank=True, related_name="+",
    )
    # Optional tube specifications: lets the pole designer pre-fill a section from a stocked tube.
    tube_length_mm = models.PositiveIntegerField(_("tube length (mm)"), null=True, blank=True)
    tube_diameter_mm = models.DecimalField(_("tube diameter, bottom (mm)"), max_digits=7, decimal_places=1, null=True, blank=True)
    tube_top_diameter_mm = models.DecimalField(
        _("tube diameter, top (mm)"), max_digits=7, decimal_places=1, null=True, blank=True,
        help_text=_("Only for conical tubes. Leave empty for a straight tube."),
    )
    tube_thickness_mm = models.DecimalField(_("wall thickness (mm)"), max_digits=5, decimal_places=2, null=True, blank=True)
    is_serialised = models.BooleanField(_("serial numbers tracked"), default=False)
    track_lots = models.BooleanField(_("lots tracked"), default=False)
    is_active = models.BooleanField(_("active"), default=True)
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        verbose_name = _("item")
        verbose_name_plural = _("items")
        ordering = ["code"]

    # --- stock helpers ----------------------------------------------------
    def stock_qty(self, location=None):
        qs = self.movements.all()
        if location is not None:
            qs = qs.filter(location=location)
        return qs.aggregate(t=models.Sum("quantity"))["t"] or Decimal("0")

    @property
    def stock_value(self):
        return self.stock_qty() * self.avg_cost

    @property
    def below_min(self):
        return self.min_stock > 0 and self.stock_qty() < self.min_stock

    @property
    def is_tube(self):
        return bool(self.tube_length_mm and self.tube_diameter_mm)


class PoleModel(BilingualNameMixin):
    """A finished product: a solar street-light pole model."""

    LOCAL = "local"
    IMPORTED = "imported"
    MIXED = "mixed"
    CONSTRUCTION_CHOICES = [
        (LOCAL, _("Made locally from assembled tubes")),
        (IMPORTED, _("Imported conical pole")),
        (MIXED, _("Imported pole with local modifications")),
    ]

    code = models.CharField(_("code"), max_length=30, unique=True)
    construction = models.CharField(_("construction"), max_length=10, choices=CONSTRUCTION_CHOICES, default=LOCAL)
    bracket_count = models.PositiveSmallIntegerField(_("number of brackets"), default=1)
    bracket_length_mm = models.PositiveIntegerField(_("bracket length (mm)"), default=1500)
    base_plate_mm = models.PositiveIntegerField(_("base plate side (mm)"), default=400)
    height_m = models.DecimalField(_("height (m)"), max_digits=5, decimal_places=2, null=True, blank=True)
    led_w = models.PositiveIntegerField(_("LED power (W)"), null=True, blank=True)
    panel_wp = models.PositiveIntegerField(_("panel power (Wp)"), null=True, blank=True)
    battery_wh = models.PositiveIntegerField(_("battery energy (Wh)"), null=True, blank=True)
    autonomy_nights = models.PositiveSmallIntegerField(_("autonomy (nights)"), null=True, blank=True)
    target_margin = models.DecimalField(
        _("target margin (%)"), max_digits=5, decimal_places=2, default=Decimal("25"),
    )
    is_active = models.BooleanField(_("active"), default=True)
    notes = models.TextField(_("notes"), blank=True)

    class Meta:
        verbose_name = _("pole model")
        verbose_name_plural = _("pole models")
        ordering = ["code"]

    @property
    def current_bom(self):
        return self.bom_versions.order_by("-version_no").first()

    # --- design summary ------------------------------------------------------
    @property
    def design_height_mm(self):
        sections = list(self.sections.all())
        return sum(s.length_mm for s in sections) - sum(s.overlap_mm for s in sections[1:])

    @property
    def steel_weight_kg(self):
        return sum((s.weight_kg for s in self.sections.all()), Decimal("0"))

    @property
    def paint_area_m2(self):
        return sum((s.outer_area_m2 for s in self.sections.all()), Decimal("0"))

    def coat_areas_m2(self):
        """Surface painted by each coat, per pole: {coat position: m²}.
        visible_coat 0 = both coats, 1 = paint 1 only, 2 = paint 2 only."""
        coats = list(self.paint_coats.all())
        areas = {c.position: Decimal("0") for c in coats}
        for s in self.sections.all():
            if not coats:
                break
            if len(coats) == 1:
                applied = [1]
            else:
                applied = {0: [1, 2], 1: [1], 2: [2]}.get(s.visible_coat, [1, 2])
            for pos in applied:
                areas[pos] += s.outer_area_m2
        return areas

    def paint_plan(self):
        """Litres per pole for each coat, from the drawing."""
        areas = self.coat_areas_m2()
        plan = []
        for c in self.paint_coats.all():
            litres = (areas.get(c.position, Decimal("0")) / c.coverage_m2_per_l) if c.coverage_m2_per_l else Decimal("0")
            label = " ".join(x for x in [f"RAL {c.ral_code}" if c.ral_code else "", c.color_name] if x) or c.color_hex
            plan.append({"coat": c.position, "color_hex": c.color_hex, "label": label, "item": c.item,
                         "litres": litres.quantize(Decimal("0.001"))})
        return plan

    def design_dict(self):
        """Everything the designer drawing needs, as plain JSON-ready data."""
        return {
            "code": self.code,
            "construction": self.construction,
            "bracket_count": self.bracket_count,
            "bracket_length_mm": self.bracket_length_mm,
            "base_plate_mm": self.base_plate_mm,
            "panel_wp": self.panel_wp,
            "led_w": self.led_w,
            "sections": [s.as_dict() for s in self.sections.all()],
            "coats": [c.as_dict() for c in self.paint_coats.all()],
        }


class PolePhoto(models.Model):
    """Photo of a pole model, shown on quotes and invoices. Kept in the database so it survives redeploys."""

    pole_model = models.OneToOneField(PoleModel, on_delete=models.CASCADE, related_name="photo")
    data = models.BinaryField(editable=False)
    version = models.PositiveIntegerField(default=1, editable=False)

    class Meta:
        verbose_name = _("pole photo")
        verbose_name_plural = _("pole photos")

    def __str__(self):
        return self.pole_model.code


class BOMVersion(models.Model):
    """Bill of materials of a pole model. A change creates a new version."""

    pole_model = models.ForeignKey(PoleModel, verbose_name=_("pole model"), on_delete=models.CASCADE, related_name="bom_versions")
    version_no = models.PositiveIntegerField(_("version"), default=1)
    valid_from = models.DateField(_("valid from"), null=True, blank=True)
    hours_cutting = models.DecimalField(_("hours: cutting"), max_digits=6, decimal_places=2, default=0)
    hours_welding = models.DecimalField(_("hours: welding"), max_digits=6, decimal_places=2, default=0)
    hours_finishing = models.DecimalField(_("hours: galvanising / painting"), max_digits=6, decimal_places=2, default=0)
    hours_assembly = models.DecimalField(_("hours: assembly"), max_digits=6, decimal_places=2, default=0)
    hours_testing = models.DecimalField(_("hours: testing"), max_digits=6, decimal_places=2, default=0)

    class Meta:
        verbose_name = _("BOM version")
        verbose_name_plural = _("BOM versions")
        unique_together = ("pole_model", "version_no")
        ordering = ["pole_model", "-version_no"]

    def __str__(self):
        return f"{self.pole_model.code} v{self.version_no}"

    @property
    def total_hours(self):
        return (self.hours_cutting + self.hours_welding + self.hours_finishing
                + self.hours_assembly + self.hours_testing)

    @property
    def material_cost(self):
        return sum((line.quantity * line.item.avg_cost for line in self.lines.select_related("item")), Decimal("0"))


class BOMLine(models.Model):
    bom = models.ForeignKey(BOMVersion, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(Item, verbose_name=_("item"), on_delete=models.PROTECT, related_name="bom_lines")
    quantity = models.DecimalField(_("quantity"), max_digits=12, decimal_places=3)

    class Meta:
        verbose_name = _("BOM line")
        verbose_name_plural = _("BOM lines")

    def __str__(self):
        return f"{self.item.code} × {self.quantity}"


STEEL_DENSITY_KG_DM3 = Decimal("7.85")
PI = Decimal("3.14159265")


class PoleSection(models.Model):
    """One tube of a pole, listed from the bottom (position 1) to the top."""

    STRAIGHT = "straight"
    CONICAL = "conical"
    SHAPE_CHOICES = [(STRAIGHT, _("Straight tube")), (CONICAL, _("Conical tube"))]

    WELDED = "welded"
    SLEEVE = "sleeve"
    SLIP = "slip"
    FLANGE = "flange"
    JOINT_CHOICES = [
        (WELDED, _("Welded")), (SLEEVE, _("Sleeve / reducer")),
        (SLIP, _("Slip-fit (overlap)")), (FLANGE, _("Bolted flange")),
    ]

    pole_model = models.ForeignKey(PoleModel, on_delete=models.CASCADE, related_name="sections")
    position = models.PositiveSmallIntegerField(_("position"))
    shape = models.CharField(_("shape"), max_length=10, choices=SHAPE_CHOICES, default=STRAIGHT)
    item = models.ForeignKey(Item, verbose_name=_("tube from stock"), on_delete=models.SET_NULL,
                             null=True, blank=True, related_name="+")
    length_mm = models.PositiveIntegerField(_("length (mm)"))
    bottom_diameter_mm = models.DecimalField(_("bottom diameter (mm)"), max_digits=7, decimal_places=1)
    top_diameter_mm = models.DecimalField(_("top diameter (mm)"), max_digits=7, decimal_places=1)
    thickness_mm = models.DecimalField(_("wall thickness (mm)"), max_digits=5, decimal_places=2, default=Decimal("3"))
    joint = models.CharField(_("joint with the section below"), max_length=10, choices=JOINT_CHOICES, default=WELDED)
    overlap_mm = models.PositiveIntegerField(_("overlap with the section below (mm)"), default=0)
    visible_coat = models.PositiveSmallIntegerField(
        _("visible paint"), default=0, help_text=_("0 = paint 1 + paint 2, 1 = paint 1 only, 2 = paint 2 only"),
    )
    note = models.CharField(_("note"), max_length=200, blank=True)

    class Meta:
        verbose_name = _("pole section")
        verbose_name_plural = _("pole sections")
        ordering = ["pole_model", "position"]

    @property
    def mean_diameter_mm(self):
        return (self.bottom_diameter_mm + self.top_diameter_mm) / 2

    @property
    def weight_kg(self):
        # Steel shell: pi x (D - t) x t x L, in dm, x 7.85 kg/dm3
        d = (self.mean_diameter_mm - self.thickness_mm) / 100
        return (PI * d * (self.thickness_mm / 100) * (Decimal(self.length_mm) / 100) * STEEL_DENSITY_KG_DM3).quantize(Decimal("0.1"))

    @property
    def outer_area_m2(self):
        return (PI * self.mean_diameter_mm / 1000 * Decimal(self.length_mm) / 1000).quantize(Decimal("0.01"))

    def as_dict(self):
        return {
            "shape": self.shape, "item": self.item_id, "length_mm": self.length_mm,
            "bottom_diameter_mm": float(self.bottom_diameter_mm), "top_diameter_mm": float(self.top_diameter_mm),
            "thickness_mm": float(self.thickness_mm), "joint": self.joint, "overlap_mm": self.overlap_mm,
            "visible_coat": self.visible_coat, "note": self.note,
        }


class PaintCoat(models.Model):
    """Paint applied to the pole: up to two coats, same colour or different."""

    pole_model = models.ForeignKey(PoleModel, on_delete=models.CASCADE, related_name="paint_coats")
    position = models.PositiveSmallIntegerField(_("coat"))
    color_hex = models.CharField(_("colour"), max_length=7, default="#8A9597")
    color_name = models.CharField(_("colour name"), max_length=60, blank=True)
    ral_code = models.CharField(_("RAL code"), max_length=12, blank=True)
    finish = models.CharField(_("finish"), max_length=20, blank=True)
    item = models.ForeignKey(Item, verbose_name=_("paint from stock"), on_delete=models.SET_NULL,
                             null=True, blank=True, related_name="+")
    coverage_m2_per_l = models.DecimalField(_("coverage (m² per litre)"), max_digits=6, decimal_places=2, default=Decimal("8"))

    class Meta:
        verbose_name = _("paint coat")
        verbose_name_plural = _("paint coats")
        ordering = ["pole_model", "position"]

    def as_dict(self):
        return {
            "color_hex": self.color_hex, "color_name": self.color_name, "ral_code": self.ral_code,
            "finish": self.finish, "item": self.item_id, "coverage_m2_per_l": float(self.coverage_m2_per_l),
        }
