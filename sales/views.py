from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from catalogue.models import Item, PoleModel
from core.models import DocumentSequence, is_admin
from core.pdf import pdf_response
from core.views import search_q
from production.models import FinishedPole
from stock.services import StockError

from . import documents, services
from .forms import CustomerForm, CustomerPaymentForm, DeliverForm, DeliveryForm, SalesOrderForm, SOLineFormSet
from .models import Customer, Delivery, SalesOrder

ZERO = Decimal("0")


# --- Customers -------------------------------------------------------------

def customer_list(request):
    qs = Customer.objects.all()
    q = request.GET.get("q", "").strip()
    qs = search_q(qs, q, ["name", "contact_name", "phone", "email", "city"])
    return render(request, "sales/customer_list.html", {"customers": qs, "q": q})


def customer_edit(request, pk=None):
    obj = get_object_or_404(Customer, pk=pk) if pk else None
    form = CustomerForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        messages.success(request, _("Customer saved."))
        if request.GET.get("for") == "sale" and not pk:
            # Created from the "New sales order" page: go back to it with this customer chosen.
            return redirect(f"{reverse('sale_new')}?customer={obj.pk}")
        return redirect("customer_detail", pk=obj.pk)
    from_sale = request.GET.get("for") == "sale"
    return render(request, "simple_form.html", {
        "form": form, "title": _("New customer") if not pk else _("Customer"),
        "back": "sale_new" if from_sale else "customer_list",
    })


def customer_detail(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    poles = (FinishedPole.objects.filter(delivery_lines__delivery__order__customer=customer,
                                         delivery_lines__delivery__status=Delivery.VALIDATED)
             .select_related("pole_model").distinct()[:100])
    return render(request, "sales/customer_detail.html", {
        "customer": customer, "orders": customer.orders.prefetch_related("lines", "payments")[:30], "poles": poles,
    })


# --- Sales orders ------------------------------------------------------------

def sale_list(request):
    qs = SalesOrder.objects.select_related("customer").prefetch_related("lines", "payments")
    q = request.GET.get("q", "").strip()
    qs = search_q(qs, q, ["number", "customer__name", "customer_ref"])
    status = request.GET.get("status")
    if status:
        qs = qs.filter(status=status)
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "sales/sale_list.html", {
        "page": page, "q": q, "status": status, "statuses": SalesOrder.STATUS_CHOICES,
    })


def sale_edit(request, pk=None):
    order = get_object_or_404(SalesOrder, pk=pk) if pk else None
    if order and not order.is_editable:
        messages.error(request, _("Only a draft order can be changed."))
        return redirect("sale_detail", pk=order.pk)
    initial = {"date": timezone.localdate()}
    customer = Customer.objects.filter(pk=request.GET.get("customer") or 0).first()
    if customer:
        initial["customer"] = customer
    from lamps.services import ensure_catalogue
    ensure_catalogue()  # every RoadSmart lamp of the catalogue can be chosen on a line
    form = SalesOrderForm(request.POST or None, instance=order, initial=initial)
    formset = SOLineFormSet(request.POST or None, instance=order or SalesOrder())
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            order = form.save(commit=False)
            if not order.pk:
                order.number = DocumentSequence.next_number("CV", order.date)
                order.created_by = request.user
            order.save()
            formset.instance = order
            formset.save()
        messages.success(request, _("Sales order %(n)s saved.") % {"n": order.number})
        if getattr(form, "customer_created", False):
            messages.success(request, _("New customer %(name)s added to your customer list.")
                             % {"name": order.customer.name})
        return redirect("sale_detail", pk=order.pk)
    return render(request, "sales/sale_form.html", {
        "form": form, "formset": formset, "order": order,
        "customers": Customer.objects.filter(is_active=True).only("name", "address", "phone"),
        "pole_models": PoleModel.objects.filter(is_active=True).order_by("code"),
        "items": Item.objects.filter(is_active=True).select_related("category").order_by("category__sort_order", "code"),
        "no_pole_models": not PoleModel.objects.filter(is_active=True).exists(),
        "no_items": not Item.objects.filter(is_active=True).exists(),
    })


def sale_detail(request, pk):
    order = get_object_or_404(SalesOrder.objects.select_related("customer", "created_by"), pk=pk)
    lines = list(order.lines.select_related("pole_model", "item"))
    for line in lines:
        line.in_stock = None if line.is_service else (services.available_poles(line.pole_model).count() if line.is_pole
                         else line.item.stock_qty())
    return render(request, "sales/sale_detail.html", {
        "order": order, "lines": lines, "deliveries": order.deliveries.select_related("location"),
        "payments": order.payments.all(), "deliver_form": DeliverForm(order=order),
        "open_delivery": order.deliveries.filter(status=Delivery.DRAFT).first(),
        "payment_form": CustomerPaymentForm(initial={"date": timezone.localdate()}),
    })


@require_POST
def sale_action(request, pk, action):
    order = get_object_or_404(SalesOrder, pk=pk)
    try:
        if action == "confirm":
            services.confirm(order)
            messages.success(request, _("Order confirmed. You can now prepare a delivery note."))
        elif action == "cancel":
            if not is_admin(request.user):
                messages.error(request, _("This action is reserved for administrators."))
            else:
                services.cancel(order)
                messages.success(request, _("Order cancelled."))
        elif action == "close":
            services.close(order)
            messages.success(request, _("Order closed; the remaining quantities will not be delivered."))
        elif action == "create-invoice":
            order = services.create_invoice(order)
            messages.success(request, _("Invoice %(n)s created.") % {"n": order.invoice_number})
        elif action == "deliver":
            form = DeliverForm(request.POST)
            if form.is_valid():
                delivery = services.create_delivery(order, request.user, form.cleaned_data["location"])
                return redirect("delivery_detail", pk=delivery.pk)
        elif action == "payment":
            form = CustomerPaymentForm(request.POST)
            if order.status in (SalesOrder.DRAFT, SalesOrder.CANCELLED):
                messages.error(request, _("Confirm the order before recording a payment."))
            elif form.is_valid():
                payment = form.save(commit=False)
                payment.order = order
                payment.created_by = request.user
                payment.save()
                messages.success(request, _("Payment recorded."))
            else:
                for errors in form.errors.values():
                    for e in errors:
                        messages.error(request, e)
    except StockError as exc:
        messages.error(request, str(exc))
    return redirect("sale_detail", pk=pk)


def _order_for_document(pk):
    return get_object_or_404(SalesOrder.objects.select_related("customer"), pk=pk)


def sale_print(request, pk):
    return pdf_response(documents.confirmation, _order_for_document(pk))


def sale_proforma(request, pk):
    return pdf_response(documents.proforma, _order_for_document(pk))


def sale_invoice(request, pk):
    order = _order_for_document(pk)
    if not order.invoice_number:
        messages.error(request, _("This order has no invoice yet."))
        return redirect("sale_detail", pk=pk)
    return pdf_response(documents.invoice, order)


# --- Delivery notes ----------------------------------------------------------

def delivery_list(request):
    qs = Delivery.objects.select_related("order__customer", "location")
    q = request.GET.get("q", "").strip()
    qs = search_q(qs, q, ["number", "order__number", "order__customer__name"])
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "sales/delivery_list.html", {"page": page, "q": q})


def _dec(value):
    try:
        return Decimal(str(value).replace(",", ".").replace(" ", "")) if value not in (None, "") else ZERO
    except InvalidOperation:
        return None


def delivery_detail(request, pk):
    delivery = get_object_or_404(Delivery.objects.select_related("order__customer", "location"), pk=pk)
    editable = delivery.status == Delivery.DRAFT
    form = DeliveryForm(request.POST or None, instance=delivery)
    lines = list(delivery.lines.select_related("so_line__pole_model", "so_line__item").prefetch_related("poles"))

    if request.method == "POST" and editable:
        if "cancel" in request.POST:
            try:
                services.cancel_delivery(delivery)
                messages.success(request, _("Delivery note cancelled."))
            except StockError as exc:
                messages.error(request, str(exc))
            return redirect("sale_detail", pk=delivery.order_id)
        if form.is_valid():
            error = None
            with transaction.atomic():
                form.save()
                for line in lines:
                    so = line.so_line
                    if so.is_pole:
                        allowed = {p.pk for p in services.available_poles(so.pole_model, exclude_delivery=delivery)}
                        chosen = [int(v) for v in request.POST.getlist(f"poles_{line.pk}") if v.isdigit()]
                        chosen = [c for c in chosen if c in allowed]
                        line.poles.set(chosen)
                        line.quantity = Decimal(len(chosen))
                    else:
                        value = _dec(request.POST.get(f"qty_{line.pk}"))
                        if value is None or value < 0:
                            error = _("%(code)s: enter a valid quantity.") % {"code": so.product_code}
                            continue
                        line.quantity = value
                    line.save(update_fields=["quantity"])
            if error:
                messages.error(request, error)
                return redirect("delivery_detail", pk=pk)
            if "validate" in request.POST:
                try:
                    services.validate_delivery(delivery, request.user)
                except StockError as exc:
                    messages.error(request, str(exc))
                    return redirect("delivery_detail", pk=pk)
                messages.success(request, _("Delivery validated: stock updated and poles marked as delivered."))
            else:
                messages.success(request, _("Delivery note saved."))
            return redirect("delivery_detail", pk=pk)

    rows = []
    for line in lines:
        so = line.so_line
        row = {"line": line, "so": so, "remaining": so.remaining_qty}
        if so.is_pole and editable:
            chosen = {p.pk for p in line.poles.all()}
            row["choices"] = [(p, p.pk in chosen) for p in
                              services.available_poles(so.pole_model, exclude_delivery=delivery)]
        else:
            row["chosen"] = list(line.poles.all())
            if not so.is_pole and editable:
                row["available"] = so.item.stock_qty(delivery.location)
        rows.append(row)
    return render(request, "sales/delivery_detail.html", {
        "delivery": delivery, "form": form, "rows": rows, "editable": editable,
    })


def delivery_print(request, pk):
    delivery = get_object_or_404(Delivery.objects.select_related("order__customer", "location"), pk=pk)
    return pdf_response(documents.delivery_note, delivery)
