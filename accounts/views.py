# accounts/views.py
# ─────────────────────────────────────────────────────────────────────────────
# Authentication views: login, logout, password change, full password-reset flow.
#
# Password reset uses Django's built-in token generator (no extra packages).
# Email is sent via Django's send_mail — configured in settings via Gmail SMTP.
#
# Role-based post-login redirect:
#   MEMBER       → /members/portal/
#   SUPER_ADMIN,
#   ADMIN,
#   SECRETARIAT  → /admin/
#   AUDITOR      → /reports/pdf/membership/
# ─────────────────────────────────────────────────────────────────────────────

import logging

from django.contrib import messages
from django.contrib.auth import (
    login  as auth_login,
    logout as auth_logout,
    update_session_auth_hash,
)
from django.contrib.auth.decorators import login_required
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.conf import settings

from .forms import (
    LoginForm,
    PasswordChangeForm,
    PasswordResetRequestForm,
    SetNewPasswordForm,
)
from .models import User

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _post_login_redirect(user: User) -> str:
    """
    Return the URL to redirect to after a successful login.

    MEMBER       → /members/portal/
    AUDITOR      → /reports/pdf/membership/ (read-only reports)
    SECRETARIAT  → /dashboard/             (analytics + notifications)
    ADMIN        → /dashboard/             (analytics + notifications)
    SUPER_ADMIN  → /dashboard/             (full access incl. /admin/)
    """
    role = user.role
    if role == User.Role.MEMBER:
        return "/members/portal/"
    if role == User.Role.AUDITOR:
        return "/reports/pdf/membership/?status=ACTIVE"
    # SECRETARIAT, ADMIN, SUPER_ADMIN → analytics dashboard
    return "/dashboard/"


# ─────────────────────────────────────────────────────────────────────────────
# 1. Login
# ─────────────────────────────────────────────────────────────────────────────

def login_view(request):
    """
    GET  → render the login form
    POST → authenticate and redirect based on role

    Template: accounts/login.html
    Context:  form — LoginForm
    """
    if request.user.is_authenticated:
        return redirect(_post_login_redirect(request.user))

    form = LoginForm(request=request, data=request.POST or None)

    if request.method == "POST" and form.is_valid():
        user = form.get_user()

        # Session expiry: 30 days if "remember me", else browser-session
        if not form.cleaned_data.get("remember_me"):
            request.session.set_expiry(0)
        else:
            request.session.set_expiry(60 * 60 * 24 * 30)

        auth_login(request, user)
        logger.info("LOGIN  user=%s  ip=%s", user.email,
                    request.META.get("REMOTE_ADDR"))

        # Honour ?next= param, fall back to role-based redirect
        next_url = request.GET.get("next") or _post_login_redirect(user)
        return redirect(next_url)

    return render(request, "accounts/login.html", {"form": form})


# ─────────────────────────────────────────────────────────────────────────────
# 2. Logout
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def logout_view(request):
    """
    POST-only logout for CSRF safety.
    GET requests simply redirect to login (graceful degradation).

    Template: None — always redirects.
    """
    if request.method == "POST":
        logger.info("LOGOUT user=%s  ip=%s", request.user.email,
                    request.META.get("REMOTE_ADDR"))
        auth_logout(request)
        messages.success(request, "You have been logged out successfully.")
    return redirect("accounts:login")


# ─────────────────────────────────────────────────────────────────────────────
# 3. Password Change (logged-in user)
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def password_change_view(request):
    """
    Allow a logged-in user to change their password.
    Keeps the session alive after change (update_session_auth_hash).

    GET  → render form
    POST → validate, save, redirect to portal dashboard (members)
           or admin (staff)

    Template: accounts/password_change.html
    Context:  form — PasswordChangeForm
    """
    form = PasswordChangeForm(user=request.user, data=request.POST or None)

    if request.method == "POST" and form.is_valid():
        form.save()
        update_session_auth_hash(request, form.user)  # keep user logged in
        messages.success(request, "Your password has been changed successfully.")
        logger.info("PASSWORD_CHANGE user=%s", request.user.email)
        return redirect(_post_login_redirect(request.user))

    return render(request, "accounts/password_change.html", {"form": form})


# ─────────────────────────────────────────────────────────────────────────────
# 4. Password Reset — Step 1: Request (enter email)
# ─────────────────────────────────────────────────────────────────────────────

def password_reset_request_view(request):
    """
    Step 1 — member enters their email address.
    Always shows a success message regardless of whether the email exists
    (prevents user enumeration).

    Template: accounts/password_reset_request.html
    Context:  form — PasswordResetRequestForm
    """
    form = PasswordResetRequestForm(request.POST or None)

    if request.method == "POST" and form.is_valid():
        user = form.get_user()  # None if email not found — handled silently
        if user:
            _send_password_reset_email(request, user)
            logger.info("PASSWORD_RESET_REQUEST email=%s", form.cleaned_data["email"])

        # Always redirect — never reveal whether the email exists
        return redirect("accounts:password-reset-sent")

    return render(request, "accounts/password_reset_request.html", {"form": form})


def _send_password_reset_email(request, user: User):
    """Build the reset link and send it via Django's email backend (Gmail SMTP)."""
    uid   = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)

    reset_url = request.build_absolute_uri(
        f"/accounts/password-reset/{uid}/{token}/"
    )

    subject = "KVA — Password Reset Request"
    body    = render_to_string("accounts/emails/password_reset_body.txt", {
        "user":      user,
        "reset_url": reset_url,
        "site_name": "Kenya Veterinary Association",
    })

    try:
        send_mail(
            subject,
            body,
            settings.DEFAULT_FROM_EMAIL,
            [user.email],
            fail_silently=False,
        )
    except Exception as exc:
        logger.exception("Failed to send password reset email to %s: %s", user.email, exc)


# ─────────────────────────────────────────────────────────────────────────────
# 5. Password Reset — Step 2: Sent confirmation page
# ─────────────────────────────────────────────────────────────────────────────

def password_reset_sent_view(request):
    """
    Step 2 — informational page telling the user to check their inbox.

    Template: accounts/password_reset_sent.html
    Context:  none
    """
    return render(request, "accounts/password_reset_sent.html")


# ─────────────────────────────────────────────────────────────────────────────
# 6. Password Reset — Step 3: Set new password (from email link)
# ─────────────────────────────────────────────────────────────────────────────

def password_reset_confirm_view(request, uidb64: str, token: str):
    """
    Step 3 — validate the UID + token from the email link, then let the
    user set a new password.

    Tokens are single-use (Django invalidates on first use).
    Expired or tampered links redirect to the "link invalid" page.

    Template: accounts/password_reset_confirm.html
    Context:  form — SetNewPasswordForm | validlink — bool
    """
    try:
        uid  = force_str(urlsafe_base64_decode(uidb64))
        user = User.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None

    valid_link = user is not None and default_token_generator.check_token(user, token)

    if not valid_link:
        return render(request, "accounts/password_reset_confirm.html",
                      {"validlink": False})

    form = SetNewPasswordForm(user=user, data=request.POST or None)

    if request.method == "POST" and form.is_valid():
        form.save()
        logger.info("PASSWORD_RESET_COMPLETE user=%s", user.email)
        return redirect("accounts:password-reset-complete")

    return render(request, "accounts/password_reset_confirm.html",
                  {"form": form, "validlink": True})


# ─────────────────────────────────────────────────────────────────────────────
# 7. Password Reset — Step 4: Success confirmation
# ─────────────────────────────────────────────────────────────────────────────

def password_reset_complete_view(request):
    """
    Step 4 — success page after password has been reset.

    Template: accounts/password_reset_complete.html
    Context:  none
    """
    return render(request, "accounts/password_reset_complete.html")