# payments/urls.py
# ─────────────────────────────────────────────────────────────────────────────
# Include in config/urls.py:
#   path("payments/", include("payments.urls", namespace="payments")),
#
# Important: the callback URL must match settings.MPESA_CALLBACK_URL exactly.
# In development, expose it with:
#   ngrok http 8000
#   → set MPESA_CALLBACK_URL = "https://<ngrok-id>.ngrok.io/payments/mpesa/callback/"
# ─────────────────────────────────────────────────────────────────────────────

from django.urls import path
from . import views

app_name = "payments"

urlpatterns = [
    # Invoice detail page (shows Pay Now button)
    path(
        "invoices/<int:invoice_id>/",
        views.invoice_detail,
        name="invoice-detail",
    ),

    # Initiate STK Push (AJAX POST from invoice detail page)
    path(
        "invoices/<int:invoice_id>/pay/",
        views.initiate_stk_push,
        name="initiate-stk-push",
    ),

    # Daraja async callback — must be reachable by Safaricom servers
    path(
        "mpesa/callback/",
        views.mpesa_callback,
        name="mpesa-callback",
    ),

    # Poll transaction status (AJAX GET — frontend polls every 3s)
    path(
        "status/<str:checkout_request_id>/",
        views.payment_status,
        name="payment-status",
    ),
]