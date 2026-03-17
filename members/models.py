from django.db import models
from django.conf import settings
from django.utils import timezone
from datetime import date
from dateutil.relativedelta import relativedelta


class MemberCategory(models.Model):
    """Top-level membership category e.g. Veterinary Surgeon, Para-Vet."""
    name         = models.CharField(max_length=100, unique=True)
    description  = models.TextField(blank=True)
    annual_fee   = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    is_active    = models.BooleanField(default=True)
    created_at   = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = "Member Category"
        verbose_name_plural = "Member Categories"
        ordering            = ["name"]

    def __str__(self):
        return self.name


class MemberSubCategory(models.Model):
    """Sub-category under a MemberCategory e.g. Graduate, Fellow."""
    category    = models.ForeignKey(
        MemberCategory, on_delete=models.CASCADE, related_name="subcategories"
    )
    name        = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    fee_override = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Leave blank to inherit category fee."
    )
    is_active   = models.BooleanField(default=True)
    created_at  = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = "Member Sub-Category"
        verbose_name_plural = "Member Sub-Categories"
        unique_together     = ("category", "name")
        ordering            = ["category", "name"]

    def __str__(self):
        return f"{self.category.name} – {self.name}"

    @property
    def effective_fee(self):
        return self.fee_override if self.fee_override is not None else self.category.annual_fee


class Member(models.Model):
    """Extended profile for a user with the MEMBER role."""

    class Status(models.TextChoices):
        ACTIVE    = "ACTIVE",    "Active"
        INACTIVE  = "INACTIVE",  "Inactive"
        SUSPENDED = "SUSPENDED", "Suspended"
        EXPIRED   = "EXPIRED",   "Expired"

    class Gender(models.TextChoices):
        MALE   = "M", "Male"
        FEMALE = "F", "Female"
        OTHER  = "O", "Other"

    # Core links
    user         = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="member_profile"
    )
    category     = models.ForeignKey(
        MemberCategory, on_delete=models.PROTECT, related_name="members"
    )
    subcategory  = models.ForeignKey(
        MemberSubCategory, on_delete=models.SET_NULL, null=True, blank=True, related_name="members"
    )

    # Bio
    membership_number = models.CharField(max_length=20, unique=True)
    gender            = models.CharField(max_length=1, choices=Gender.choices, blank=True)
    date_of_birth     = models.DateField(null=True, blank=True)
    national_id       = models.CharField(max_length=20, blank=True)
    kra_pin           = models.CharField(max_length=20, blank=True)
    address           = models.TextField(blank=True)
    county            = models.CharField(max_length=60, blank=True)
    employer          = models.CharField(max_length=150, blank=True)
    qualification     = models.CharField(max_length=150, blank=True)
    profile_photo     = models.ImageField(upload_to="members/photos/", null=True, blank=True)

    # Status & Expiry
    status            = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    date_joined       = models.DateField(default=date.today)
    membership_expiry = models.DateField(null=True, blank=True)

    created_at  = models.DateTimeField(auto_now_add=True)
    updated_at  = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = "Member"
        verbose_name_plural = "Members"
        ordering            = ["membership_number"]

    def __str__(self):
        return f"{self.membership_number} – {self.user.get_full_name()}"

    # ---------- computed helpers ----------
    @property
    def is_active_member(self):
        return self.status == self.Status.ACTIVE and not self.is_expired

    @property
    def is_expired(self):
        if self.membership_expiry is None:
            return False
        return date.today() > self.membership_expiry

    @property
    def days_until_expiry(self):
        if self.membership_expiry is None:
            return None
        delta = self.membership_expiry - date.today()
        return delta.days  # negative means already expired

    def renew_membership(self, years=1):
        """Extend membership by `years` from today or current expiry, whichever is later."""
        base = max(date.today(), self.membership_expiry or date.today())
        self.membership_expiry = base + relativedelta(years=years)
        if self.status == self.Status.EXPIRED:
            self.status = self.Status.ACTIVE
        self.save(update_fields=["membership_expiry", "status"])

    def sync_expiry_status(self):
        """Call this via a periodic task to auto-set EXPIRED status."""
        if self.is_expired and self.status == self.Status.ACTIVE:
            self.status = self.Status.EXPIRED
            self.save(update_fields=["status"])


# ─────────────────────────────────────────────────────────────────────────────
# Member Supporting Documents
# ─────────────────────────────────────────────────────────────────────────────

def _member_doc_upload_path(instance, filename):
    """Store under members/documents/<membership_number>/<filename>."""
    return f"members/documents/{instance.member.membership_number}/{filename}"


class MemberDocument(models.Model):
    """
    A supporting document uploaded by or on behalf of a member.
    Examples: academic certificates, ID copies, good-standing letters.
    """

    class DocType(models.TextChoices):
        ACADEMIC_CERT   = "ACADEMIC",    "Academic Certificate"
        ID_COPY         = "ID",          "ID / Passport Copy"
        GOOD_STANDING   = "STANDING",    "Letter of Good Standing"
        RENEWAL_DOCS    = "RENEWAL",     "Renewal Documents"
        OTHER           = "OTHER",       "Other"

    member      = models.ForeignKey(
        Member, on_delete=models.CASCADE, related_name="documents"
    )
    doc_type    = models.CharField(
        max_length=20, choices=DocType.choices, default=DocType.OTHER
    )
    title       = models.CharField(
        max_length=150,
        help_text="Brief description, e.g. 'BVM Certificate – UoN 2019'"
    )
    file        = models.FileField(
        upload_to=_member_doc_upload_path,
        help_text="PDF, JPG or PNG. Max 5 MB."
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL, null=True, blank=True,
        related_name="uploaded_documents",
        help_text="User who uploaded this file."
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    is_verified = models.BooleanField(
        default=False,
        help_text="Set by secretariat/admin once document is reviewed."
    )
    notes       = models.TextField(
        blank=True,
        help_text="Internal secretariat notes about this document."
    )

    class Meta:
        ordering = ["-uploaded_at"]
        verbose_name        = "Member Document"
        verbose_name_plural = "Member Documents"

    def __str__(self):
        return f"{self.member.membership_number} — {self.title}"

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.file and hasattr(self.file, "size"):
            max_bytes = 5 * 1024 * 1024  # 5 MB
            if self.file.size > max_bytes:
                raise ValidationError(
                    f"File size {self.file.size / 1024 / 1024:.1f} MB exceeds the 5 MB limit."
                )
        # Allow only PDF, JPG, PNG
        if self.file and hasattr(self.file, "name"):
            ext = self.file.name.rsplit(".", 1)[-1].lower()
            if ext not in ("pdf", "jpg", "jpeg", "png"):
                raise ValidationError(
                    "Only PDF, JPG and PNG files are accepted."
                )