"""
Analytics: trends of purchases, spending, production and stock over a chosen period, with Excel export.
All amounts in FCFA. Sales and margins will join this page with the Sales module.
"""
from collections import OrderedDict, defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import F, Max, Sum
from django.db.models.functions import TruncMonth
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import dateformat, timezone
from django.utils.translation import gettext as _, gettext_lazy as _l

from catalogue.models import Item
from core.permissions import costs_required
from production.models import FinishedPole, PolePaintUsage, ProductionOrder
from purchasing.models import ReceiptLine, SupplierPayment
from stock.models import MovementKind, StockMovement

ZERO = Decimal("0")
PERIODS = [(3, _l("3 months")), (6, _l("6 months")), (12, _l("12 months")), (24, _l("24 months"))]


def _month_starts(n, today=None):
    today = today or timezone.localdate()
    first = today.replace(day=1)
    months = []
    y, m = first.year, first.month
    for _i in range(n):
        months.append(date(y, m, 1))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(months))


def _month_end(d):
    nxt = date(d.year + (d.month // 12), d.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def _by_month(qs, date_field, value_expr):
    rows = qs.annotate(m=TruncMonth(date_field)).values("m").annotate(v=Sum(value_expr))
    return {r["m"]: r["v"] or ZERO for r in rows}


def compute(n_months):
    months = _month_starts(n_months)
    start, end = months[0], _month_end(months[-1])
    labels = [dateformat.format(m, "N Y") for m in months]

    mv = StockMovement.objects.filter(date__gte=start, date__lte=end)
    value = F("quantity") * F("unit_cost")

    purchases = _by_month(mv.filter(kind=MovementKind.RECEIPT), "date", value)
    payments = _by_month(SupplierPayment.objects.filter(date__gte=start, date__lte=end), "date", "amount")

    orders = ProductionOrder.objects.filter(status=ProductionOrder.COMPLETED, completed_on__gte=start,
                                            completed_on__lte=end).select_related("pole_model")
    prod = defaultdict(lambda: defaultdict(lambda: ZERO))
    for o in orders:
        k = o.completed_on.replace(day=1)
        p = prod[k]
        p["poles"] += o.qty_produced
        p["materials"] += o.cost_materials
        p["paint"] += o.cost_paint
        p["labour"] += o.cost_labour
        p["overhead"] += o.cost_overhead
        p["extras"] += o.cost_extras
        p["std"] += o.std_unit_cost * o.qty_produced

    # Stock value at each month end: book value of raw materials (movements at cost) + finished poles in stock.
    raw_value, fin_value = [], []
    for m in months:
        e = _month_end(m)
        raw = StockMovement.objects.filter(date__lte=e).aggregate(t=Sum(value))["t"] or ZERO
        fin = (FinishedPole.objects.filter(produced_on__lte=e).exclude(status=FinishedPole.SCRAPPED)
               .exclude(status=FinishedPole.DELIVERED).aggregate(t=Sum("unit_cost"))["t"] or ZERO)
        raw_value.append(raw)
        fin_value.append(fin)

    monthly = []
    for i, m in enumerate(months):
        p = prod.get(m, {})
        poles = p.get("poles", 0) if p else 0
        total = sum((p.get(k, ZERO) for k in ("materials", "paint", "labour", "overhead", "extras")), ZERO) if p else ZERO
        monthly.append({
            "label": labels[i], "purchases": purchases.get(m, ZERO), "payments": payments.get(m, ZERO),
            "poles": poles, "materials": p.get("materials", ZERO) if p else ZERO, "paint": p.get("paint", ZERO) if p else ZERO,
            "labour": p.get("labour", ZERO) if p else ZERO, "overhead": p.get("overhead", ZERO) if p else ZERO,
            "extras": p.get("extras", ZERO) if p else ZERO, "production_cost": total,
            "avg_cost": (total / poles) if poles else None, "avg_std": (p["std"] / poles) if poles else None,
            "stock_raw": raw_value[i], "stock_finished": fin_value[i],
        })

    # Consumption (issues to production, less returns) by category and by item
    issues = mv.filter(kind__in=[MovementKind.PROD_ISSUE, MovementKind.PROD_RETURN])
    by_cat = OrderedDict()
    for r in (issues.values("item__category__name_fr", "item__category__name_en").annotate(v=Sum(value)).order_by("v")):
        name = r["item__category__name_en"] if _lang_en() and r["item__category__name_en"] else r["item__category__name_fr"]
        by_cat[name] = -(r["v"] or ZERO)
    by_cat = OrderedDict(sorted(((k, v) for k, v in by_cat.items() if v > 0), key=lambda kv: -kv[1]))
    top_items = []
    for r in issues.values("item_id", "item__code", "item__name_fr", "item__name_en", "item__unit").annotate(
            q=Sum("quantity"), v=Sum(value)).order_by("v")[:10]:
        if -(r["v"] or 0) > 0:
            top_items.append({"code": r["item__code"], "name": (r["item__name_en"] if _lang_en() and r["item__name_en"] else r["item__name_fr"]),
                              "qty": -r["q"], "unit": r["item__unit"], "value": -r["v"]})

    # Purchases by supplier (validated receipts, landed cost)
    by_sup = OrderedDict()
    for r in (ReceiptLine.objects.filter(receipt__status="validated", receipt__date__gte=start, receipt__date__lte=end)
              .values("receipt__order__supplier__name").annotate(v=Sum(F("quantity") * F("landed_unit_cost"))).order_by("-v")):
        by_sup[r["receipt__order__supplier__name"]] = r["v"] or ZERO

    # Per model: actual vs standard, paint per pole
    models = OrderedDict()
    for o in orders:
        d = models.setdefault(o.pole_model.code, {"name": o.pole_model.name, "poles": 0, "actual": ZERO, "std": ZERO, "orders": 0})
        d["poles"] += o.qty_produced
        d["actual"] += o.total_cost
        d["std"] += o.std_unit_cost * o.qty_produced
        d["orders"] += 1
    paint_rows = (PolePaintUsage.objects.filter(pole__produced_on__gte=start, pole__produced_on__lte=end)
                  .values("pole__pole_model__code").annotate(l=Sum("litres")))
    paint_by_model = {r["pole__pole_model__code"]: r["l"] for r in paint_rows}
    model_rows = []
    for code, d in models.items():
        avg = d["actual"] / d["poles"] if d["poles"] else ZERO
        std = d["std"] / d["poles"] if d["poles"] else ZERO
        model_rows.append({"code": code, "name": d["name"], "orders": d["orders"], "poles": d["poles"], "avg": avg, "std": std,
                           "var": ((avg - std) / std * 100) if std else None,
                           "paint": (paint_by_model.get(code, ZERO) / d["poles"]) if d["poles"] else ZERO})

    # Slow-moving stock: items with stock but no issue for 90 days or more
    cutoff = timezone.localdate() - timedelta(days=90)
    last_out = dict(StockMovement.objects.filter(quantity__lt=0).values("item").annotate(d=Max("date")).values_list("item", "d"))
    slow = []
    stock = StockMovement.objects.values("item").annotate(q=Sum("quantity"))
    items = {i.pk: i for i in Item.objects.filter(pk__in=[r["item"] for r in stock])}
    for r in stock:
        if r["q"] <= 0:
            continue
        last = last_out.get(r["item"])
        if last is None or last < cutoff:
            it = items[r["item"]]
            slow.append({"code": it.code, "name": it.name, "qty": r["q"], "unit": it.unit, "value": r["q"] * it.avg_cost,
                         "last": last, "days": (timezone.localdate() - last).days if last else None})
    slow.sort(key=lambda x: -x["value"])

    poles_total = sum(m["poles"] for m in monthly)
    cost_total = sum((m["production_cost"] for m in monthly), ZERO)
    kpis = {
        "purchases": sum((m["purchases"] for m in monthly), ZERO),
        "payments": sum((m["payments"] for m in monthly), ZERO),
        "poles": poles_total, "production_cost": cost_total,
        "avg_cost": (cost_total / poles_total) if poles_total else None,
        "paint_litres": sum((r["l"] or ZERO for r in paint_rows), ZERO),
        "stock_now": raw_value[-1] + fin_value[-1],
    }
    return {"months": monthly, "by_cat": by_cat, "by_sup": by_sup, "top_items": top_items, "models": model_rows,
            "slow": slow, "kpis": kpis, "start": start, "end": end}


def _lang_en():
    from django.utils.translation import get_language
    return (get_language() or "fr").startswith("en")


def _period(request):
    try:
        n = int(request.GET.get("months", 12))
    except ValueError:
        n = 12
    return n if n in dict(PERIODS) else 12


@costs_required
def dashboard(request):
    n = _period(request)
    data = compute(n)
    f = float
    chart = {
        "labels": [m["label"] for m in data["months"]],
        "purchases": [f(m["purchases"]) for m in data["months"]],
        "payments": [f(m["payments"]) for m in data["months"]],
        "poles": [m["poles"] for m in data["months"]],
        "materials": [f(m["materials"]) for m in data["months"]],
        "paint": [f(m["paint"]) for m in data["months"]],
        "labour": [f(m["labour"]) for m in data["months"]],
        "overhead": [f(m["overhead"]) for m in data["months"]],
        "extras": [f(m["extras"]) for m in data["months"]],
        "avg_cost": [f(m["avg_cost"]) if m["avg_cost"] is not None else None for m in data["months"]],
        "avg_std": [f(m["avg_std"]) if m["avg_std"] is not None else None for m in data["months"]],
        "stock_raw": [f(m["stock_raw"]) for m in data["months"]],
        "stock_finished": [f(m["stock_finished"]) for m in data["months"]],
        "cat_labels": list(data["by_cat"].keys()), "cat_values": [f(v) for v in data["by_cat"].values()],
        "sup_labels": list(data["by_sup"].keys()), "sup_values": [f(v) for v in data["by_sup"].values()],
        "t": {
            "purchases": _("Purchases received"), "payments": _("Paid to suppliers"), "poles": _("Poles produced"),
            "materials": _("Materials"), "paint": _("Paint"), "labour": _("Labour"), "overhead": _("Overhead"),
            "extras": _("Extra costs"), "avg_cost": _("Actual cost per pole"), "avg_std": _("Standard cost per pole"),
            "stock_raw": _("Materials in stock"), "stock_finished": _("Finished poles in stock"),
            "value": _("Value"), "month": _("Month"), "showData": _("Show the data"), "hideData": _("Hide the data"),
        },
    }
    return render(request, "analytics/dashboard.html", {"d": data, "chart": chart, "n": n, "periods": PERIODS})


@costs_required
def export_xlsx(request):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    n = _period(request)
    data = compute(n)
    wb = Workbook()
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="1C1C1E")
    money = '#,##0" FCFA"'

    def sheet(ws, title, headers, rows, money_cols=(), num_fmt=None):
        ws.title = title[:31]
        ws.append(headers)
        for c in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=c)
            cell.font, cell.fill, cell.alignment = head_font, head_fill, Alignment(vertical="center", wrap_text=True)
        for r in rows:
            ws.append([float(v) if isinstance(v, Decimal) else v for v in r])
        for c in range(1, len(headers) + 1):
            ws.column_dimensions[get_column_letter(c)].width = 22 if c > 1 else 28
            if c in money_cols:
                for row in ws.iter_rows(min_row=2, min_col=c, max_col=c):
                    row[0].number_format = money
            elif num_fmt and c in num_fmt:
                for row in ws.iter_rows(min_row=2, min_col=c, max_col=c):
                    row[0].number_format = num_fmt[c]
        ws.freeze_panes = "A2"

    sheet(wb.active, _("Monthly"), [
        _("Month"), _("Purchases received"), _("Paid to suppliers"), _("Poles produced"), _("Materials"), _("Paint"),
        _("Labour"), _("Overhead"), _("Extra costs"), _("Production cost"), _("Actual cost per pole"),
        _("Standard cost per pole"), _("Materials in stock"), _("Finished poles in stock")],
        [[m["label"], m["purchases"], m["payments"], m["poles"], m["materials"], m["paint"], m["labour"], m["overhead"],
          m["extras"], m["production_cost"], m["avg_cost"], m["avg_std"], m["stock_raw"], m["stock_finished"]]
         for m in data["months"]], money_cols=(2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14))
    sheet(wb.create_sheet(), _("Consumption by category"), [_("Category"), _("Value")],
          [[k, v] for k, v in data["by_cat"].items()], money_cols=(2,))
    sheet(wb.create_sheet(), _("Purchases by supplier"), [_("Supplier"), _("Value")],
          [[k, v] for k, v in data["by_sup"].items()], money_cols=(2,))
    sheet(wb.create_sheet(), _("Most used items"), [_("Code"), _("Item"), _("Quantity"), _("Unit"), _("Value")],
          [[r["code"], r["name"], r["qty"], r["unit"], r["value"]] for r in data["top_items"]], money_cols=(5,))
    sheet(wb.create_sheet(), _("Cost per pole model"), [
        _("Model"), _("Name"), _("Orders"), _("Poles produced"), _("Actual cost per pole"), _("Standard cost per pole"),
        _("Variance (%)"), _("Paint per pole (L)")],
        [[r["code"], r["name"], r["orders"], r["poles"], r["avg"], r["std"],
          float(r["var"]) if r["var"] is not None else None, r["paint"]] for r in data["models"]],
        money_cols=(5, 6), num_fmt={7: "0.0", 8: "0.000"})
    sheet(wb.create_sheet(), _("Slow-moving stock"), [_("Code"), _("Item"), _("Quantity"), _("Unit"), _("Value"), _("Last issue")],
          [[r["code"], r["name"], r["qty"], r["unit"], r["value"], r["last"]] for r in data["slow"]], money_cols=(5,),
          num_fmt={6: "DD/MM/YYYY"})

    resp = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="solarpole-analyses-{data["start"]:%Y%m}-{data["end"]:%Y%m}.xlsx"'
    wb.save(resp)
    return resp
