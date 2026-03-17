# accounts/urls.py
# ─────────────────────────────────────────────────────────────────────────────
# Include in config/urls.py:
#   path("accounts/", include("accounts.urls", namespace="accounts")),
#
# Then add to settings.py:
#   LOGIN_URL          = "accounts:login"
#   LOGIN_REDIRECT_URL = "members:dashboard"   (overridden per role in view)
#   LOGOUT_REDIRECT_URL = "accounts:login"
# ─────────────────────────────────────────────────────────────────────────────

from django.urls import path
from . import views

app_name = "accounts"

urlpatterns = [
    # Login / Logout
    path("login/",  views.login_view,  name="login"),
    path("logout/", views.logout_view, name="logout"),

    # Password change (must be logged in)
    path("password-change/", views.password_change_view, name="password-change"),

    # Password reset — 4-step flow
    path("password-reset/",
         views.password_reset_request_view,  name="password-reset"),
    path("password-reset/sent/",
         views.password_reset_sent_view,     name="password-reset-sent"),
    path("password-reset/<uidb64>/<token>/",
         views.password_reset_confirm_view,  name="password-reset-confirm"),
    path("password-reset/complete/",
         views.password_reset_complete_view, name="password-reset-complete"),
]