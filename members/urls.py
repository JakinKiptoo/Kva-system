# members/urls.py
# ─────────────────────────────────────────────────────────────────────────────
# Member Self-Service Portal URL configuration.
#
# Include in config/urls.py:
#   path("members/portal/", include("members.urls", namespace="members")),
# ─────────────────────────────────────────────────────────────────────────────

from django.urls import path
from . import views

app_name = "members"

urlpatterns = [
    # Portal home / dashboard
    path(
        "",
        views.portal_dashboard,
        name="dashboard",
    ),

    # Read-only profile view
    path(
        "profile/",
        views.member_profile,
        name="profile",
    ),

    # Editable bio fields  (§4 — "View & update personal bio data")
    path(
        "update-bio/",
        views.update_bio,
        name="update-bio",
    ),

    # Payment statements & invoice history  (§4 — "Access payment statements & invoices")
    path(
        "statements/",
        views.payment_statements,
        name="statements",
    ),

    # PDF receipt download  (§4 — "Download receipts")
    path(
        "receipts/<str:receipt_number>/download/",
        views.download_receipt,
        name="download-receipt",
    ),

    # SMS & email communications log  (§4 — "View official communications & notices")
    path(
        "communications/",
        views.communications,
        name="communications",
    ),

    # Digital membership card / status  (§4 — "View membership status & expiry")
    path(
        "membership-status/",
        views.membership_status,
        name="membership-status",
    ),
    path("documents/upload/",            views.upload_document, name="upload-document"),
    path("documents/<int:doc_id>/delete/", views.delete_document,  name="delete-document"),
]