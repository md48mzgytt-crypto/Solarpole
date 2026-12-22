from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path

from catalogue import views as cat
from core import views as core
from core.forms import LoginForm
from production import views as prd
from analytics import views as ana
from purchasing import views as pur
from sales import views as sal
from lamps import views as lmp
from stock import views as stk

urlpatterns = [
    path("", core.dashboard, name="dashboard"),
    path("login/", auth_views.LoginView.as_view(authentication_form=LoginForm), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("password/", auth_views.PasswordChangeView.as_view(success_url="/"), name="password_change"),
    path("language/", core.set_language, name="set_language"),
    path("settings/", core.company_settings, name="company_settings"),
    path("admin/", admin.site.urls),

    # Catalogue
    path("items/", cat.item_list, name="item_list"),
    path("items/new/", cat.item_edit, name="item_new"),
    path("items/<int:pk>/", cat.item_detail, name="item_detail"),
    path("items/<int:pk>/edit/", cat.item_edit, name="item_edit"),
    path("categories/", cat.category_list, name="category_list"),
    path("categories/new/", cat.category_edit, name="category_new"),
    path("categories/<int:pk>/edit/", cat.category_edit, name="category_edit"),
    path("pole-models/", cat.pole_model_list, name="pole_model_list"),
    path("pole-models/new/", cat.pole_model_edit, name="pole_model_new"),
    path("pole-models/<int:pk>/", cat.pole_model_edit, name="pole_model_edit"),
    path("pole-models/<int:pk>/copy/", cat.pole_model_copy, name="pole_model_copy"),

    path("pole-models/<int:pk>/photo/", cat.pole_photo, name="pole_photo"),
    path("pole-models/<int:pk>/photo/upload/", cat.pole_photo_upload, name="pole_photo_upload"),

    path("lamps/", lmp.lamp_catalogue, name="lamp_catalogue"),
    path("lamps/new/", lmp.lamp_edit, name="lamp_new"),
    path("lamps/load-roadsmart/", lmp.lamp_load_catalogue, name="lamp_load_catalogue"),
    path("lamps/fetch-photos/", lmp.lamp_fetch_all_photos, name="lamp_fetch_all_photos"),
    path("lamps/<int:pk>/", lmp.lamp_detail, name="lamp_detail"),
    path("lamps/<int:pk>/edit/", lmp.lamp_edit, name="lamp_edit"),
    path("lamps/<int:pk>/photos/", lmp.lamp_photos, name="lamp_photos"),
    path("lamps/<int:pk>/fetch-photos/", lmp.lamp_fetch_photos, name="lamp_fetch_photos"),
    path("lamps/photo/<int:pk>/", lmp.lamp_photo, name="lamp_photo"),

    path("pole-models/<int:pk>/bom/", prd.bom_edit, name="bom_edit"),

    # Production
    path("production/", prd.order_list, name="production_list"),
    path("production/new/", prd.order_new, name="production_new"),
    path("production/<int:pk>/", prd.order_detail, name="production_detail"),
    path("production/<int:pk>/<str:action>/", prd.order_action, name="production_action"),
    path("production/poles/", prd.pole_stock, name="pole_stock"),
    path("production/poles/<int:pk>/", prd.pole_detail, name="pole_detail"),
    path("production/settings/", prd.cost_settings, name="cost_settings"),

    # Analytics
    path("analytics/", ana.dashboard, name="analytics"),
    path("analytics/export.xlsx", ana.export_xlsx, name="analytics_export"),

    # Stock
    path("stock/", stk.stock_by_location_view, name="stock_by_location"),
    path("stock/movements/", stk.movement_list, name="movement_list"),
    path("stock/movements/new/", stk.movement_new, name="movement_new"),
    path("stock/locations/", stk.location_list, name="location_list"),
    path("stock/locations/new/", stk.location_edit, name="location_new"),
    path("stock/locations/<int:pk>/edit/", stk.location_edit, name="location_edit"),
    path("stock/inventory/", stk.inventory_list, name="inventory_list"),
    path("stock/inventory/new/", stk.inventory_new, name="inventory_new"),
    path("stock/inventory/<int:pk>/", stk.inventory_detail, name="inventory_detail"),
    path("stock/inventory/<int:pk>/print/", stk.inventory_print, name="inventory_print"),

    # Purchasing
    path("purchasing/suppliers/", pur.supplier_list, name="supplier_list"),
    path("purchasing/suppliers/new/", pur.supplier_edit, name="supplier_new"),
    path("purchasing/suppliers/<int:pk>/", pur.supplier_detail, name="supplier_detail"),
    path("purchasing/suppliers/<int:pk>/edit/", pur.supplier_edit, name="supplier_edit"),
    path("purchasing/orders/", pur.order_list, name="order_list"),
    path("purchasing/orders/new/", pur.order_edit, name="order_new"),
    path("purchasing/orders/<int:pk>/", pur.order_detail, name="order_detail"),
    path("purchasing/orders/<int:pk>/edit/", pur.order_edit, name="order_edit"),
    path("purchasing/orders/<int:pk>/print/", pur.order_print, name="order_print"),
    path("purchasing/orders/<int:pk>/<str:action>/", pur.order_action, name="order_action"),
    path("purchasing/pole-imports/", pur.pole_import_list, name="pole_import_list"),
    path("purchasing/pole-imports/new/", pur.pole_import_edit, name="pole_import_new"),
    path("purchasing/pole-imports/<int:pk>/", pur.pole_import_detail, name="pole_import_detail"),
    path("purchasing/pole-imports/<int:pk>/edit/", pur.pole_import_edit, name="pole_import_edit"),
    path("purchasing/pole-imports/<int:pk>/<str:action>/", pur.pole_import_action, name="pole_import_action"),
    path("purchasing/receipts/", pur.receipt_list, name="receipt_list"),
    path("purchasing/receipts/<int:pk>/", pur.receipt_detail, name="receipt_detail"),
    path("purchasing/invoices/", pur.invoice_list, name="invoice_list"),
    path("purchasing/invoices/new/", pur.invoice_edit, name="invoice_new"),
    path("purchasing/invoices/<int:pk>/", pur.invoice_detail, name="invoice_detail"),
    path("purchasing/invoices/<int:pk>/edit/", pur.invoice_edit, name="invoice_edit"),

    # Sales & distribution
    path("sales/customers/", sal.customer_list, name="customer_list"),
    path("sales/customers/new/", sal.customer_edit, name="customer_new"),
    path("sales/customers/<int:pk>/", sal.customer_detail, name="customer_detail"),
    path("sales/customers/<int:pk>/edit/", sal.customer_edit, name="customer_edit"),
    path("sales/", sal.sale_list, name="sale_list"),
    path("sales/new/", sal.sale_edit, name="sale_new"),
    path("sales/<int:pk>/", sal.sale_detail, name="sale_detail"),
    path("sales/<int:pk>/edit/", sal.sale_edit, name="sale_edit"),
    path("sales/<int:pk>/print/", sal.sale_print, name="sale_print"),
    path("sales/<int:pk>/proforma/", sal.sale_proforma, name="sale_proforma"),
    path("sales/<int:pk>/invoice/", sal.sale_invoice, name="sale_invoice"),
    path("sales/<int:pk>/<str:action>/", sal.sale_action, name="sale_action"),
    path("sales/deliveries/", sal.delivery_list, name="delivery_list"),
    path("sales/deliveries/<int:pk>/", sal.delivery_detail, name="delivery_detail"),
    path("sales/deliveries/<int:pk>/print/", sal.delivery_print, name="delivery_print"),

    path("logo/", core.company_logo, name="company_logo"),
    path("settings/stamp/", core.company_stamp, name="company_stamp"),
    path("healthz/", core.healthz, name="healthz"),
    path("settings/backup/", core.download_backup, name="download_backup"),
    path("settings/activity/", core.activity_log, name="activity_log"),
    path("settings/activity/unlock/<int:pk>/", core.unlock_login, name="unlock_login"),
]
