from decimal import Decimal

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core.models import DocumentSequence, can_see_costs, is_admin
from core.pdf import pdf_response
from core.permissions import costs_required
from core.views import search_q
from stock.services import StockError

from . import documents
from .forms import (PoleImportForm, PoleImportLineFormSet, POLineFormSet, PurchaseOrderForm, ReceiptForm, ReceiptLineFormSet, ReceiveForm, SupplierForm,
                    SupplierInvoiceForm, SupplierPaymentForm)
from .models import PoleImport, PurchaseOrder, Receipt, Supplier, SupplierInvoice
from .pole_imports import cancel_pole_import, receive_pole_import
from .services import compute_landed_costs, create_receipt_from_order, validate_receipt

ZERO = Decimal("0")


# --- Suppliers ------------------------------------------------------------

def supplier_list(request):
    qs = Supplier.objects.all()
    q = request.GET.get("q", "").strip()
    qs = search_q(qs, q, ["name", "contact_name", "phone", "email", "country"])
    return render(request, "purchasing/supplier_list.html", {"suppliers": qs, "q": q})


def supplier_edit(request, pk=None):
    obj = get_object_or_404(Supplier, pk=pk) if pk else None
    form = SupplierForm(request.POST or None, instance=obj)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        messages.success(request, _("Supplier saved."))
        return redirect("supplier_detail", pk=obj.pk)
    return render(request, "simple_form.html", {"form": form, "title": _("Supplier"), "back": "supplier_list"})


def supplier_detail(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    return render(request, "purchasing/supplier_detail.html", {
        "supplier": supplier, "orders": supplier.orders.all()[:20],
        "invoices": supplier.invoices.all()[:20],
    })


# --- Purchase orders ------------------------------------------------------

def order_list(request):
    qs = PurchaseOrder.objects.select_related("supplier").prefetch_related("lines")
    q = request.GET.get("q", "").strip()
    qs = search_q(qs, q, ["number", "supplier__name"])
    status = request.GET.get("status")
    if status:
        qs = qs.filter(status=status)
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "purchasing/order_list.html", {
        "page": page, "q": q, "status": status, "statuses": PurchaseOrder.STATUS_CHOICES,
    })


def order_edit(request, pk=None):
    order = get_object_or_404(PurchaseOrder, pk=pk) if pk else None
    if order and not order.is_editable:
        messages.error(request, _("Only a draft order can be changed."))
        return redirect("order_detail", pk=order.pk)
    initial = {"date": timezone.localdate()}
    supplier = Supplier.objects.filter(pk=request.GET.get("supplier") or 0).first()
    if supplier:
        initial.update({"supplier": supplier, "currency": supplier.currency})
    form = PurchaseOrderForm(request.POST or None, instance=order, initial=initial)
    formset = POLineFormSet(request.POST or None, instance=order or PurchaseOrder())
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            order = form.save(commit=False)
            if not order.pk:
                order.number = DocumentSequence.next_number("BC", order.date)
                order.created_by = request.user
            order.save()
            formset.instance = order
            formset.save()
        messages.success(request, _("Purchase order %(n)s saved.") % {"n": order.number})
        return redirect("order_detail", pk=order.pk)
    return render(request, "purchasing/order_form.html", {"form": form, "formset": formset, "order": order})


def order_detail(request, pk):
    order = get_object_or_404(PurchaseOrder.objects.select_related("supplier", "created_by"), pk=pk)
    return render(request, "purchasing/order_detail.html", {
        "order": order, "lines": order.lines.select_related("item"),
        "receipts": order.receipts.all(), "receive_form": ReceiveForm(),
    })


@require_POST
def order_action(request, pk, action):
    order = get_object_or_404(PurchaseOrder, pk=pk)
    if action == "send" and order.status == PurchaseOrder.DRAFT:
        if not order.lines.exists():
            messages.error(request, _("Add at least one line before sending."))
        else:
            order.status = PurchaseOrder.SENT
            order.save(update_fields=["status"])
            messages.success(request, _("Order marked as sent to the supplier."))
    elif action == "cancel" and order.status in (PurchaseOrder.DRAFT, PurchaseOrder.SENT):
        if not is_admin(request.user):
            messages.error(request, _("This action is reserved for administrators."))
        else:
            order.status = PurchaseOrder.CANCELLED
            order.save(update_fields=["status"])
            messages.success(request, _("Order cancelled."))
    elif action == "close" and order.status == PurchaseOrder.PARTIAL:
        order.status = PurchaseOrder.CLOSED
        order.save(update_fields=["status"])
        messages.success(request, _("Order closed; remaining quantities will not be received."))
    elif action == "receive":
        form = ReceiveForm(request.POST)
        if form.is_valid():
            try:
                receipt = create_receipt_from_order(order, request.user, form.cleaned_data["location"])
            except StockError as exc:
                messages.error(request, str(exc))
            else:
                return redirect("receipt_detail", pk=receipt.pk)
    return redirect("order_detail", pk=pk)


def order_print(request, pk):
    order = get_object_or_404(PurchaseOrder.objects.select_related("supplier", "created_by"), pk=pk)
    return pdf_response(documents.purchase_order, order)


# --- Receipts -------------------------------------------------------------

def receipt_list(request):
    qs = Receipt.objects.select_related("order__supplier", "location")
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "purchasing/receipt_list.html", {"page": page})


def receipt_detail(request, pk):
    receipt = get_object_or_404(Receipt.objects.select_related("order__supplier", "location"), pk=pk)
    editable = receipt.status == Receipt.DRAFT
    form = ReceiptForm(request.POST or None, instance=receipt)
    formset = ReceiptLineFormSet(request.POST or None, instance=receipt,
                                 queryset=receipt.lines.select_related("item", "po_line"))
    if request.method == "POST" and editable:
        if "cancel" in request.POST:
            # Never delete: the draft is kept, marked cancelled, and moves no stock.
            receipt.status = Receipt.CANCELLED
            receipt.save(update_fields=["status"])
            messages.success(request, _("Draft receipt cancelled. It is kept for the record and moves no stock."))
            return redirect("order_detail", pk=receipt.order_id)
        if form.is_valid() and formset.is_valid():
            form.save()
            formset.save()
            if "validate" in request.POST:
                try:
                    validate_receipt(receipt, request.user)
                except StockError as exc:
                    messages.error(request, str(exc))
                    return redirect("receipt_detail", pk=pk)
                messages.success(request, _("Receipt validated: stock and average costs updated."))
            else:
                messages.success(request, _("Receipt saved. Check the landed unit costs, then validate."))
            return redirect("receipt_detail", pk=pk)
    preview = compute_landed_costs(receipt) if editable else {}
    rows = []
    for f in formset.forms:
        line = f.instance
        rows.append({
            "form": f, "line": line,
            "landed": preview.get(line.id) if editable else line.landed_unit_cost,
            "remaining": line.po_line.remaining_qty,
        })
    return render(request, "purchasing/receipt_detail.html", {
        "receipt": receipt, "form": form, "formset": formset, "rows": rows, "editable": editable,
    })


# --- Supplier invoices & payments -----------------------------------------

@costs_required
def invoice_list(request):
    qs = SupplierInvoice.objects.select_related("supplier", "order").prefetch_related("payments")
    show = request.GET.get("show", "open")
    invoices = list(qs)
    if show == "open":
        invoices = [i for i in invoices if i.balance > 0]
    elif show == "overdue":
        invoices = [i for i in invoices if i.is_overdue]
    total = sum((i.balance for i in invoices), ZERO)
    return render(request, "purchasing/invoice_list.html", {"invoices": invoices, "show": show, "total": total})


@costs_required
def invoice_edit(request, pk=None):
    obj = get_object_or_404(SupplierInvoice, pk=pk) if pk else None
    initial = {"date": timezone.localdate()}
    if request.GET.get("order"):
        order = PurchaseOrder.objects.filter(pk=request.GET["order"]).first()
        if order:
            initial.update({"order": order, "supplier": order.supplier,
                            "amount": round(order.total_xaf)})
    form = SupplierInvoiceForm(request.POST or None, instance=obj, initial=initial)
    if request.method == "POST" and form.is_valid():
        inv = form.save(commit=False)
        if not inv.pk:
            inv.created_by = request.user
        if not inv.due_date:
            inv.due_date = inv.date + timezone.timedelta(days=inv.supplier.payment_terms_days)
        inv.save()
        messages.success(request, _("Supplier invoice saved."))
        return redirect("invoice_detail", pk=inv.pk)
    return render(request, "simple_form.html", {
        "form": form, "title": _("Supplier invoice"), "back": "invoice_list",
        "help": _("Leave the due date empty to use the supplier's payment terms."),
    })


@costs_required
def invoice_detail(request, pk):
    inv = get_object_or_404(SupplierInvoice.objects.select_related("supplier", "order"), pk=pk)
    form = SupplierPaymentForm(request.POST or None,
                               initial={"date": timezone.localdate(), "amount": inv.balance})
    if request.method == "POST" and form.is_valid():
        pay = form.save(commit=False)
        if pay.amount <= 0 or pay.amount > inv.balance:
            form.add_error("amount", _("The amount must be between 1 and the balance due."))
        else:
            pay.invoice = inv
            pay.created_by = request.user
            pay.save()
            messages.success(request, _("Payment recorded."))
            return redirect("invoice_detail", pk=pk)
    return render(request, "purchasing/invoice_detail.html", {
        "inv": inv, "payments": inv.payments.all(), "form": form,
    })


# --- Imported poles -------------------------------------------------------

def pole_import_list(request):
    qs = PoleImport.objects.select_related("supplier", "location").prefetch_related("lines")
    q = request.GET.get("q", "").strip()
    qs = search_q(qs, q, ["number", "supplier__name", "container_ref"])
    page = Paginator(qs, 30).get_page(request.GET.get("page"))
    return render(request, "purchasing/pole_import_list.html", {"page": page, "q": q})


def pole_import_edit(request, pk=None):
    imp = get_object_or_404(PoleImport, pk=pk) if pk else None
    if imp and not imp.is_editable:
        messages.error(request, _("Only a draft pole import can be changed."))
        return redirect("pole_import_detail", pk=imp.pk)
    from catalogue.models import PoleModel
    from stock.models import Location
    show = can_see_costs(request.user)
    initial = {"date": timezone.localdate()}
    supplier = Supplier.objects.filter(pk=request.GET.get("supplier") or 0).first()
    if supplier:
        initial.update({"supplier": supplier, "currency": supplier.currency})
    store = (Location.objects.filter(is_active=True, kind=Location.FINISHED).first()
             or Location.objects.filter(is_active=True).first())
    if store:
        initial["location"] = store
    form = PoleImportForm(request.POST or None, instance=imp, initial=initial, show_costs=show)
    formset = PoleImportLineFormSet(request.POST or None, instance=imp or PoleImport(), show_costs=show)
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            imp = form.save(commit=False)
            if not imp.pk:
                imp.number = DocumentSequence.next_number("IMP", imp.date)
                imp.created_by = request.user
            imp.save()
            formset.instance = imp
            formset.save()
        messages.success(request, _("Pole import %(n)s saved.") % {"n": imp.number})
        return redirect("pole_import_detail", pk=imp.pk)
    return render(request, "purchasing/pole_import_form.html", {
        "form": form, "formset": formset, "imp": imp,
        "pole_models": PoleModel.objects.filter(is_active=True).order_by("code"),
        "no_suppliers": not Supplier.objects.filter(is_active=True).exists(),
    })


def pole_import_detail(request, pk):
    imp = get_object_or_404(PoleImport.objects.select_related("supplier", "location", "created_by"), pk=pk)
    return render(request, "purchasing/pole_import_detail.html", {
        "imp": imp, "lines": imp.lines.select_related("pole_model"),
        "poles": imp.poles.select_related("pole_model", "location"),
    })


@require_POST
def pole_import_action(request, pk, action):
    imp = get_object_or_404(PoleImport, pk=pk)
    try:
        if action == "receive":
            if not can_see_costs(request.user):
                messages.error(request, _("Receiving sets the cost of the poles: ask an administrator to do it."))
            else:
                poles = receive_pole_import(imp, request.user)
                messages.success(request, _("%(n)s poles added to the finished pole stock, ready to sell.")
                                 % {"n": len(poles)})
        elif action == "cancel":
            if not is_admin(request.user):
                messages.error(request, _("This action is reserved for administrators."))
            else:
                cancel_pole_import(imp)
                messages.success(request, _("Pole import cancelled. It is kept for the record."))
    except StockError as exc:
        messages.error(request, str(exc))
    return redirect("pole_import_detail", pk=pk)
