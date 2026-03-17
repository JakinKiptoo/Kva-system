# dashboard/urls.py
from django.urls import path
from . import views

app_name = "dashboard"

urlpatterns = [
    path("",                        views.overview,                   name="overview"),
    path("audit-log/",              views.audit_log_list,             name="audit-log"),
    # Chart JSON endpoints
    path("charts/membership-trend/",   views.chart_membership_trend,    name="chart-membership-trend"),
    path("charts/payment-trend/",      views.chart_payment_trend,       name="chart-payment-trend"),
    path("charts/by-status/",          views.chart_membership_by_status, name="chart-by-status"),
    path("charts/by-category/",        views.chart_membership_by_category, name="chart-by-category"),
]