# config/urls.py
# ─────────────────────────────────────────────────────────────────────────────
# Master URL configuration for KVA_SYSTEM.
# ─────────────────────────────────────────────────────────────────────────────

from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from django.views.generic import RedirectView

urlpatterns = [
    # ── Root → redirect to login ─────────────────────────────────────────────
    # Unauthenticated users land on login; login_required views then bounce
    # them back to their intended destination automatically.
    path("", RedirectView.as_view(url="/accounts/login/", permanent=False), name="home"),

    # ── Django admin ──────────────────────────────────────────────────────────
    path("admin/", admin.site.urls),

    # ── Authentication (login, logout, password reset) ────────────────────────
    # accounts:login         →  /accounts/login/
    # accounts:logout        →  /accounts/logout/
    # accounts:password-reset → /accounts/password-reset/
    path("accounts/", include("accounts.urls", namespace="accounts")),

    # ── Member Self-Service Portal ────────────────────────────────────────────
    # members:dashboard      →  /members/portal/
    # members:profile        →  /members/portal/profile/
    # members:update-bio     →  /members/portal/update-bio/
    # members:statements     →  /members/portal/statements/
    path("members/portal/", include("members.urls", namespace="members")),

    # ── Payments & M-Pesa ─────────────────────────────────────────────────────
    # payments:invoice-detail    →  /payments/invoices/<id>/
    # payments:initiate-stk-push →  /payments/invoices/<id>/pay/
    # payments:mpesa-callback    →  /payments/mpesa/callback/
    # payments:payment-status    →  /payments/status/<checkout_id>/
    path("payments/", include("payments.urls", namespace="payments")),

    # ── Reports (PDF + Excel) ─────────────────────────────────────────────────
    path("reports/", include("reports.urls", namespace="reports")),

    # ── Voting / Elections ────────────────────────────────────────────────────
    path("voting/", include("voting.urls", namespace="voting")),

    # ── Events & ticketing ────────────────────────────────────────────────────
    path("events/", include("events.urls", namespace="events")),

    # ── Notifications (secretariat send interface + AT delivery webhook) ──────
    path("notifications/", include("notifications.urls", namespace="notifications")),

    # ── Dashboard & analytics ─────────────────────────────────────────────────
    path("dashboard/", include("dashboard.urls", namespace="dashboard")),
]

# ── Development: serve media and static files via Django ──────────────────────
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL,  document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)