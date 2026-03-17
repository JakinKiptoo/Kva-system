# reports/urls.py

from django.urls import path
from . import views

app_name = "reports"

urlpatterns = [
    # ── Hub: reports landing page ──────────────────────────────────────────
    path("",    views.reports_hub, name="hub"),

    # ── PDF endpoints ──────────────────────────────────────────────────────
    path("pdf/membership/",                              views.membership_pdf_view,            name="membership-pdf"),
    path("pdf/payments/",                                views.payment_summary_pdf_view,        name="payments-pdf"),
    path("pdf/expiry/",                                  views.expiry_list_pdf_view,            name="expiry-pdf"),
    path("pdf/elections/<int:election_id>/results/",     views.election_results_pdf_view,       name="election-results-pdf"),
    path("pdf/events/<int:event_id>/attendance/",        views.event_attendance_pdf_view,       name="event-attendance-pdf"),

    # ── Excel endpoints ────────────────────────────────────────────────────
    path("excel/membership/",                            views.membership_excel_view,           name="membership-excel"),
    path("excel/payments/",                              views.payments_excel_view,             name="payments-excel"),
    path("excel/elections/<int:election_id>/results/",   views.election_results_excel_view,     name="election-results-excel"),
    path("excel/events/<int:event_id>/attendance/",      views.event_attendance_excel_view,     name="event-attendance-excel"),

    # ── CSV endpoints ──────────────────────────────────────────────────────────
    path("csv/membership/",  views.membership_csv_view,   name="membership-csv"),
    path("csv/payments/",    views.payments_csv_view,     name="payments-csv"),
    path("csv/backup/",      views.full_backup_csv_view,  name="full-backup-csv"),
]