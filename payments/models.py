from django.db import models
from django.conf import settings
from django.utils import timezone
import uuid


class Invoice(models.Model):
    """Auto-generated invoice tied to a member for annual subscription or ad-hoc fees."""

    class Status(models.TextChoices):
        PENDING   = "PENDING",   "Pending"
        PAID      = "PAID",      "Paid"
        PARTIAL   = "PARTIAL",   "Partial"
        CANCELLED = "CANCELLED", "Cancelled"
        OVERDUE   = "OVERDUE",   "Overdue"

    class InvoiceType(models.TextChoices):
        ANNUAL_SUBSCRIPTION = "SUBSCRIPTION", "Annual Subscription"
        REGISTRATION        = "REGISTRATION", "Registration Fee"
        CPD                 = "CPD",          "CPD / Event Fee"
        OTHER               = "OTHER",        "Other"

    invoice_number  = models.CharField(max_length=30, unique=True, editable=False)
    member          = models.ForeignKey(
        "members.Member", on_delete=models.PROTECT, related_name="invoices"
    )
    invoice_type    = models.CharField(
        max_length=20, choices=InvoiceType.choices, default=InvoiceType.ANNUAL_SUBSCRIPTION
    )
    amount          = models.DecimalField(max_digits=10, decimal_places=2)
    amount_paid     = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    status          = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    due_date        = models.DateField()
    description     = models.TextField(blank=True)

    created_by      = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="invoices_created"
    )
    created_at      = models.DateTimeField(auto_now_add=True)
    updated_at      = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = "Invoice"
        verbose_name_plural = "Invoices"
        ordering            = ["-created_at"]

    def __str__(self):
        return f"{self.invoice_number} – {self.member} – KES {self.amount}"

    def save(self, *args, **kwargs):
        if not self.invoice_number:
            self.invoice_number = self._generate_invoice_number()
        super().save(*args, **kwargs)

    @staticmethod
    def _generate_invoice_number():
        year  = timezone.now().year
        uid   = uuid.uuid4().hex[:6].upper()
        return f"KVA-{year}-{uid}"

    @property
    def balance_due(self):
        return self.amount - self.amount_paid

    def apply_payment(self, amount_received):
        """Update paid amount and set status accordingly."""
        self.amount_paid += amount_received
        if self.amount_paid >= self.amount:
            self.status = self.Status.PAID
        elif self.amount_paid > 0:
            self.status = self.Status.PARTIAL
        self.save(update_fields=["amount_paid", "status"])


class MpesaTransaction(models.Model):
    """Stores M-Pesa STK Push request and callback data."""

    class TransactionStatus(models.TextChoices):
        INITIATED = "INITIATED", "Initiated"
        SUCCESS   = "SUCCESS",   "Success"
        FAILED    = "FAILED",    "Failed"
        TIMEOUT   = "TIMEOUT",   "Timeout"
        CANCELLED = "CANCELLED", "Cancelled"

    # Links
    invoice  = models.ForeignKey(
        Invoice, on_delete=models.SET_NULL, null=True, blank=True, related_name="mpesa_transactions"
    )
    member   = models.ForeignKey(
        "members.Member", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="mpesa_transactions"
    )

    # STK Push request fields
    phone_number         = models.CharField(max_length=15)
    amount               = models.DecimalField(max_digits=10, decimal_places=2)
    account_reference    = models.CharField(max_length=50)
    transaction_desc     = models.CharField(max_length=150, blank=True)
    merchant_request_id  = models.CharField(max_length=100, blank=True)
    checkout_request_id  = models.CharField(max_length=100, blank=True, db_index=True)

    # Callback / result fields
    result_code          = models.CharField(max_length=10, blank=True, null=True)
    result_desc          = models.TextField(blank=True)
    mpesa_receipt_number = models.CharField(max_length=50, blank=True)
    transaction_date     = models.CharField(max_length=20, blank=True)  # Daraja returns string

    status    = models.CharField(
        max_length=10, choices=TransactionStatus.choices, default=TransactionStatus.INITIATED
    )
    raw_response = models.JSONField(default=dict, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name        = "M-Pesa Transaction"
        verbose_name_plural = "M-Pesa Transactions"
        ordering            = ["-created_at"]

    def __str__(self):
        return f"{self.checkout_request_id or 'PENDING'} – {self.status} – KES {self.amount}"

    def process_callback(self, callback_data: dict):
        """Parse Daraja STK callback and update record. Returns True if payment succeeded."""
        body      = callback_data.get("Body", {}).get("stkCallback", {})
        self.result_code = str(body.get("ResultCode", ""))
        self.result_desc = body.get("ResultDesc", "")
        self.raw_response = callback_data

        if self.result_code == "0":
            self.status = self.TransactionStatus.SUCCESS
            items = body.get("CallbackMetadata", {}).get("Item", [])
            for item in items:
                if item.get("Name") == "MpesaReceiptNumber":
                    self.mpesa_receipt_number = item.get("Value", "")
                if item.get("Name") == "TransactionDate":
                    self.transaction_date = str(item.get("Value", ""))
        elif self.result_code == "1032":
            self.status = self.TransactionStatus.CANCELLED
        else:
            self.status = self.TransactionStatus.FAILED

        self.save()

        if self.status == self.TransactionStatus.SUCCESS and self.invoice:
            self.invoice.apply_payment(float(self.amount))
            # Trigger membership renewal
            try:
                self.member.renew_membership(years=1)
            except Exception:
                pass

        return self.status == self.TransactionStatus.SUCCESS


class PaymentReceipt(models.Model):
    """Human-readable receipt generated after successful payment."""
    receipt_number = models.CharField(max_length=30, unique=True, editable=False)
    invoice        = models.OneToOneField(Invoice, on_delete=models.PROTECT, related_name="receipt")
    transaction    = models.OneToOneField(
        MpesaTransaction, on_delete=models.SET_NULL, null=True, blank=True, related_name="receipt"
    )
    issued_at      = models.DateTimeField(auto_now_add=True)
    pdf_file       = models.FileField(upload_to="receipts/", null=True, blank=True)

    class Meta:
        verbose_name        = "Payment Receipt"
        verbose_name_plural = "Payment Receipts"
        ordering            = ["-issued_at"]

    def __str__(self):
        return self.receipt_number

    def save(self, *args, **kwargs):
        if not self.receipt_number:
            uid = uuid.uuid4().hex[:8].upper()
            self.receipt_number = f"RCPT-{timezone.now().year}-{uid}"
        super().save(*args, **kwargs)