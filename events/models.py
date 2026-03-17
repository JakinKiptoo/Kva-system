# events/models.py
# ─────────────────────────────────────────────────────────────────────────────
# Models: EventCategory → Event → Ticket → TicketPurchase
#                                        → Attendance
#
# Payment integration: TicketPurchase links to payments.Invoice so it passes
# through the existing M-Pesa STK Push + callback flow without duplication.
# Free tickets bypass invoicing entirely via the is_free property.
# ─────────────────────────────────────────────────────────────────────────────

from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone
import uuid


class EventCategory(models.Model):
    """Top-level classification: AGM, Training, CPD, Election, Social, etc."""
    name        = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    is_active   = models.BooleanField(default=True)
    created_at  = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = "Event Category"
        verbose_name_plural = "Event Categories"
        ordering            = ["name"]

    def __str__(self):
        return self.name


class Event(models.Model):
    """A KVA event — AGM, training day, CPD seminar, election day, etc."""

    class Status(models.TextChoices):
        DRAFT      = "DRAFT",      "Draft"
        PUBLISHED  = "PUBLISHED",  "Published"
        ONGOING    = "ONGOING",    "Ongoing"
        COMPLETED  = "COMPLETED",  "Completed"
        CANCELLED  = "CANCELLED",  "Cancelled"

    # Identity
    title        = models.CharField(max_length=200)
    slug         = models.SlugField(max_length=220, unique=True, blank=True)
    category     = models.ForeignKey(
        EventCategory, on_delete=models.PROTECT, related_name="events"
    )
    description  = models.TextField(blank=True)
    banner       = models.ImageField(upload_to="events/banners/", null=True, blank=True)

    # Scheduling
    start_datetime = models.DateTimeField()
    end_datetime   = models.DateTimeField()
    registration_deadline = models.DateTimeField(
        null=True, blank=True,
        help_text="Last datetime members can register. Defaults to event start."
    )

    # Venue
    venue        = models.CharField(max_length=200, blank=True)
    county       = models.CharField(max_length=60, blank=True)
    is_virtual   = models.BooleanField(default=False)
    virtual_link = models.URLField(blank=True, help_text="Zoom/Teams link for virtual events.")

    # Capacity
    capacity     = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Leave blank for unlimited capacity."
    )

    # Status
    status       = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)

    # Audit
    created_by   = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, related_name="events_created"
    )
    created_at   = models.DateTimeField(auto_now_add=True)
    updated_at   = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = "Event"
        verbose_name_plural = "Events"
        ordering            = ["-start_datetime"]

    def __str__(self):
        return f"{self.title} ({self.start_datetime:%d %b %Y})"

    def save(self, *args, **kwargs):
        # Auto-generate slug from title + year if not set.
        if not self.slug:
            from django.utils.text import slugify
            year = self.start_datetime.year if self.start_datetime else timezone.now().year
            self.slug = slugify(f"{self.title}-{year}-{uuid.uuid4().hex[:4]}")
        super().save(*args, **kwargs)

    # ── Computed helpers ──────────────────────────────────────────────────────

    @property
    def is_registration_open(self):
        """True when the event is published and the registration window is still open."""
        now      = timezone.now()
        deadline = self.registration_deadline or self.start_datetime
        return self.status == self.Status.PUBLISHED and now <= deadline

    @property
    def seats_remaining(self):
        """
        None means unlimited capacity; otherwise returns integer seats left.

        TicketPurchase links to Ticket (not directly to Event), so the correct
        reverse path is ticket__event, not self.ticket_purchases (which would
        raise AttributeError — no such reverse relation exists on Event).
        """
        if self.capacity is None:
            return None
        confirmed = TicketPurchase.objects.filter(
            ticket__event=self,
            status=TicketPurchase.PurchaseStatus.CONFIRMED,
        ).count()
        return max(self.capacity - confirmed, 0)

    @property
    def is_full(self):
        remaining = self.seats_remaining
        return remaining is not None and remaining == 0


class Ticket(models.Model):
    """
    A ticket type for an event — e.g. "Early Bird", "Standard", "VIP", "Free".
    One event can have multiple ticket types (different prices / quotas).
    """
    class TicketType(models.TextChoices):
        FREE      = "FREE",      "Free"
        PAID      = "PAID",      "Paid"
        MEMBERS   = "MEMBERS",   "Members Only"
        VIP       = "VIP",       "VIP"

    event        = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="tickets")
    name         = models.CharField(max_length=100, help_text='e.g. "Early Bird", "Standard"')
    ticket_type  = models.CharField(max_length=10, choices=TicketType.choices, default=TicketType.PAID)
    price        = models.DecimalField(
        max_digits=10, decimal_places=2, default=0,
        help_text="Set to 0 for free tickets."
    )
    quota        = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Max tickets of this type. Leave blank to share event capacity."
    )
    description  = models.TextField(blank=True)
    sale_start   = models.DateTimeField(null=True, blank=True)
    sale_end     = models.DateTimeField(null=True, blank=True)
    is_active    = models.BooleanField(default=True)
    created_at   = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = "Ticket"
        verbose_name_plural = "Tickets"
        ordering            = ["event", "price"]

    def __str__(self):
        price_str = "Free" if self.is_free else f"KES {self.price}"
        return f"{self.name} — {self.event.title} ({price_str})"

    @property
    def is_free(self):
        return self.ticket_type == self.TicketType.FREE or self.price == 0

    @property
    def is_on_sale(self):
        now = timezone.now()
        if self.sale_start and now < self.sale_start:
            return False
        if self.sale_end and now > self.sale_end:
            return False
        return self.is_active

    @property
    def tickets_sold(self):
        return self.purchases.filter(
            status=TicketPurchase.PurchaseStatus.CONFIRMED
        ).count()

    @property
    def quota_remaining(self):
        if self.quota is None:
            return None
        return max(self.quota - self.tickets_sold, 0)


class TicketPurchase(models.Model):
    """
    Records a member's purchase (or free registration) for a Ticket.

    Payment integration:
      - For paid tickets: an Invoice is created in payments.Invoice with
        InvoiceType.CPD; the member pays via M-Pesa STK Push through the
        existing payments flow.  invoice.status == PAID marks this as CONFIRMED.
      - For free tickets: invoice is left null and status is set to CONFIRMED
        immediately on creation.

    The reference_code is printed on the digital ticket / QR code.
    """
    class PurchaseStatus(models.TextChoices):
        PENDING   = "PENDING",   "Pending Payment"
        CONFIRMED = "CONFIRMED", "Confirmed"
        CANCELLED = "CANCELLED", "Cancelled"
        REFUNDED  = "REFUNDED",  "Refunded"

    # Core links
    ticket   = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="purchases")
    member   = models.ForeignKey(
        "members.Member", on_delete=models.PROTECT, related_name="ticket_purchases"
    )

    # Payment link — null for free tickets
    invoice  = models.ForeignKey(
        "payments.Invoice", on_delete=models.SET_NULL,
        null=True, blank=True, related_name="ticket_purchases"
    )

    # Ticket identity
    reference_code = models.CharField(max_length=20, unique=True, editable=False)
    status         = models.CharField(
        max_length=10, choices=PurchaseStatus.choices, default=PurchaseStatus.PENDING
    )
    quantity       = models.PositiveSmallIntegerField(
        default=1, help_text="Usually 1. Group bookings can be > 1."
    )
    notes          = models.TextField(blank=True)

    purchased_at   = models.DateTimeField(auto_now_add=True)
    confirmed_at   = models.DateTimeField(null=True, blank=True)
    cancelled_at   = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name        = "Ticket Purchase"
        verbose_name_plural = "Ticket Purchases"
        unique_together     = ("ticket", "member")   # one purchase record per member per ticket type
        ordering            = ["-purchased_at"]

    def __str__(self):
        return f"{self.reference_code} — {self.member} — {self.ticket}"

    def save(self, *args, **kwargs):
        if not self.reference_code:
            self.reference_code = self._generate_reference()
        super().save(*args, **kwargs)

    @staticmethod
    def _generate_reference():
        year = timezone.now().year
        uid  = uuid.uuid4().hex[:6].upper()
        return f"TKT-{year}-{uid}"

    def clean(self):
        # Prevent purchase if event is not taking registrations
        if not self.ticket.event.is_registration_open:
            raise ValidationError(
                f"Registration for '{self.ticket.event.title}' is not currently open."
            )
        # Prevent purchase if ticket is not on sale
        if not self.ticket.is_on_sale:
            raise ValidationError(
                f"The ticket type '{self.ticket.name}' is not currently available."
            )
        # Prevent overbooking at ticket quota level
        remaining = self.ticket.quota_remaining
        if remaining is not None and self.quantity > remaining:
            raise ValidationError(
                f"Only {remaining} ticket(s) of type '{self.ticket.name}' remain."
            )
        # Prevent overbooking at event capacity level
        if self.ticket.event.is_full:
            raise ValidationError(
                f"'{self.ticket.event.title}' has reached its maximum capacity."
            )

    def confirm(self):
        """Mark as confirmed — called after successful M-Pesa callback or for free tickets."""
        self.status       = self.PurchaseStatus.CONFIRMED
        self.confirmed_at = timezone.now()
        self.save(update_fields=["status", "confirmed_at"])

    def cancel(self):
        self.status       = self.PurchaseStatus.CANCELLED
        self.cancelled_at = timezone.now()
        self.save(update_fields=["status", "cancelled_at"])


class Attendance(models.Model):
    """
    Check-in record for a member at an event.
    Created when a member physically arrives and is verified on the day.
    Separate from TicketPurchase to allow walk-ins to be recorded for free events.
    """
    class CheckInMethod(models.TextChoices):
        QR_SCAN  = "QR",     "QR Code Scan"
        MANUAL   = "MANUAL", "Manual Entry"
        ONLINE   = "ONLINE", "Online Check-in"

    event          = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="attendances")
    member         = models.ForeignKey(
        "members.Member", on_delete=models.PROTECT, related_name="attendances"
    )
    ticket_purchase = models.OneToOneField(
        TicketPurchase, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="attendance"
    )

    checked_in_at  = models.DateTimeField(default=timezone.now)
    checked_out_at = models.DateTimeField(null=True, blank=True)
    check_in_method = models.CharField(
        max_length=6, choices=CheckInMethod.choices, default=CheckInMethod.MANUAL
    )
    checked_in_by  = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="check_ins_performed"
    )
    notes          = models.TextField(blank=True)

    class Meta:
        verbose_name        = "Attendance"
        verbose_name_plural = "Attendance Records"
        unique_together     = ("event", "member")
        ordering            = ["-checked_in_at"]

    def __str__(self):
        return f"{self.member} @ {self.event.title} ({self.checked_in_at:%d %b %Y %H:%M})"

    def check_out(self):
        self.checked_out_at = timezone.now()
        self.save(update_fields=["checked_out_at"])

    @property
    def duration_minutes(self):
        if self.checked_out_at:
            delta = self.checked_out_at - self.checked_in_at
            return int(delta.total_seconds() / 60)
        return None