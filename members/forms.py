# members/forms.py
# ─────────────────────────────────────────────────────────────────────────────
# Forms used by the Member Self-Service Portal.
#
# MemberBioForm   — editable bio fields on Member (no sensitive fields)
# UserContactForm — editable contact fields on User (email, phone, name)
#
# Sensitive fields that members cannot change themselves:
#   membership_number, category, subcategory, status, membership_expiry,
#   date_joined, profile_photo (handled separately with a dedicated endpoint)
# ─────────────────────────────────────────────────────────────────────────────

from django import forms
from django.utils.translation import gettext_lazy as _

from .models import Member
from accounts.models import User


class MemberBioForm(forms.ModelForm):
    """
    Lets a member update their own bio details.
    Excludes all admin-controlled fields.
    """

    class Meta:
        model  = Member
        fields = [
            "gender",
            "date_of_birth",
            "national_id",
            "kra_pin",
            "address",
            "county",
            "employer",
            "qualification",
            "profile_photo",
        ]
        widgets = {
            "gender": forms.Select(attrs={"class": "form-select"}),
            "date_of_birth": forms.DateInput(
                attrs={"class": "form-control", "type": "date"}
            ),
            "national_id": forms.TextInput(attrs={
                "class":       "form-control",
                "placeholder": "e.g. 12345678",
                "maxlength":   "20",
            }),
            "kra_pin": forms.TextInput(attrs={
                "class":       "form-control",
                "placeholder": "e.g. A001234567B",
                "maxlength":   "20",
            }),
            "address": forms.Textarea(attrs={
                "class": "form-control",
                "rows":  3,
                "placeholder": "P.O. Box / physical address",
            }),
            "county": forms.TextInput(attrs={
                "class":       "form-control",
                "placeholder": "e.g. Nairobi",
            }),
            "employer": forms.TextInput(attrs={
                "class":       "form-control",
                "placeholder": "Current employer",
            }),
            "qualification": forms.TextInput(attrs={
                "class":       "form-control",
                "placeholder": "e.g. BVM, MVSc",
            }),
            "profile_photo": forms.ClearableFileInput(attrs={
                "class": "form-control",
                "accept": "image/*",
            }),
        }
        labels = {
            "kra_pin":      "KRA PIN",
            "national_id":  "National ID Number",
            "qualification": "Academic / Professional Qualification",
        }
        help_texts = {
            "profile_photo": _("Upload a clear passport-size photo. "
                               "Max 2 MB. JPEG or PNG preferred."),
            "kra_pin":       _("Required for CPD certificate generation."),
        }

    def clean_profile_photo(self):
        photo = self.cleaned_data.get("profile_photo")
        if photo and hasattr(photo, "size"):
            max_bytes = 2 * 1024 * 1024  # 2 MB
            if photo.size > max_bytes:
                raise forms.ValidationError(
                    _("Profile photo must be smaller than 2 MB. "
                      f"Your file is {photo.size / 1024 / 1024:.1f} MB.")
                )
        return photo


class UserContactForm(forms.ModelForm):
    """
    Lets a member update their own contact details on the User record.
    Email is included but must be unique — validated accordingly.
    Password is intentionally excluded (use the dedicated change-password flow).
    """

    class Meta:
        model  = User
        fields = ["first_name", "last_name", "email", "phone_number"]
        widgets = {
            "first_name": forms.TextInput(attrs={
                "class":       "form-control",
                "placeholder": "First name",
            }),
            "last_name": forms.TextInput(attrs={
                "class":       "form-control",
                "placeholder": "Last name",
            }),
            "email": forms.EmailInput(attrs={
                "class":       "form-control",
                "placeholder": "you@example.com",
            }),
            "phone_number": forms.TextInput(attrs={
                "class":       "form-control",
                "placeholder": "+254 7XX XXX XXX",
                "maxlength":   "15",
            }),
        }

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        # Ensure uniqueness, excluding the current user's own record
        qs = User.objects.filter(email=email).exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(
                _("That email address is already registered to another account.")
            )
        return email

    def clean_phone_number(self):
        phone = self.cleaned_data.get("phone_number", "").strip()
        # Normalise: strip spaces and dashes, accept +254 or 07XX formats
        phone = phone.replace(" ", "").replace("-", "")
        if phone and not (phone.startswith("+") or phone.startswith("0")):
            raise forms.ValidationError(
                _("Enter a valid phone number starting with +254 or 07XX.")
            )
        if len(phone) > 15:
            raise forms.ValidationError(
                _("Phone number must be 15 characters or fewer.")
            )
        return phone