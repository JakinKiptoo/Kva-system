# accounts/forms.py
# ─────────────────────────────────────────────────────────────────────────────
# All authentication-related forms for the KVA system.
# Uses email (not username) as the login identifier, matching our custom User.
# ─────────────────────────────────────────────────────────────────────────────

from django import forms
from django.contrib.auth import authenticate
from django.contrib.auth.forms import (
    PasswordChangeForm      as _PasswordChangeForm,
    SetPasswordForm         as _SetPasswordForm,
)
from django.utils.translation import gettext_lazy as _

from .models import User


class LoginForm(forms.Form):
    """Email + password login form."""

    email = forms.EmailField(
        label=_("Email Address"),
        widget=forms.EmailInput(attrs={
            "autofocus":    True,
            "autocomplete": "email",
            "placeholder":  "you@example.com",
            "class":        "form-control",
        }),
    )
    password = forms.CharField(
        label=_("Password"),
        widget=forms.PasswordInput(attrs={
            "autocomplete": "current-password",
            "placeholder":  "••••••••",
            "class":        "form-control",
        }),
    )
    remember_me = forms.BooleanField(
        required=False,
        label=_("Remember me for 30 days"),
    )

    def __init__(self, request=None, *args, **kwargs):
        # Store request so we can call authenticate() properly
        self.request = request
        self._user   = None
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        email    = cleaned.get("email",    "").strip().lower()
        password = cleaned.get("password", "")

        if email and password:
            self._user = authenticate(
                self.request, username=email, password=password
            )
            if self._user is None:
                raise forms.ValidationError(
                    _("No active account found with those credentials. "
                      "Please check your email and password."),
                    code="invalid_login",
                )
            if not self._user.is_active:
                raise forms.ValidationError(
                    _("This account has been deactivated. "
                      "Please contact the KVA secretariat."),
                    code="inactive",
                )
        return cleaned

    def get_user(self) -> User:
        return self._user


class PasswordChangeForm(_PasswordChangeForm):
    """
    Thin wrapper around Django's built-in PasswordChangeForm.
    Adds Bootstrap classes so templates need no extra logic.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.update({"class": "form-control"})


class PasswordResetRequestForm(forms.Form):
    """Step 1 of password reset — collect the member's email."""

    email = forms.EmailField(
        label=_("Email Address"),
        widget=forms.EmailInput(attrs={
            "autofocus":   True,
            "placeholder": "you@example.com",
            "class":       "form-control",
        }),
    )

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        # We don't reveal whether the email exists (security best practice),
        # but we store the lookup result for the view to use.
        self._user = User.objects.filter(email=email, is_active=True).first()
        return email

    def get_user(self):
        """Returns the User if found, else None. Never raises."""
        return getattr(self, "_user", None)


class SetNewPasswordForm(_SetPasswordForm):
    """
    Step 3 of password reset — set the new password after token validation.
    Thin wrapper that adds Bootstrap classes.
    """
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.update({"class": "form-control"})