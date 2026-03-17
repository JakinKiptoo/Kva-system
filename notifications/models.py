from django.db import models
from django.conf import settings


class NotificationTemplate(models.Model):
    """Reusable message templates for SMS and Email."""

    class Channel(models.TextChoices):
        SMS   = "SMS",   "SMS"
        EMAIL = "EMAIL", "Email"
        BOTH  = "BOTH",  "SMS & Email"

    name        = models.CharField(max_length=100, unique=True)
    channel     = models.CharField(max_length=5, choices=Channel.choices)
    subject     = models.CharField(max_length=200, blank=True, help_text="Used for Email only.")
    body        = models.TextField(
        help_text="Use {{ member_name }}, {{ expiry_date }}, {{ invoice_number }} as placeholders."
    )
    is_active   = models.BooleanField(default=True)
    created_at  = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = "Notification Template"
        verbose_name_plural = "Notification Templates"

    def __str__(self):
        return f"[{self.channel}] {self.name}"


class SMSLog(models.Model):
    """Log of every SMS dispatched via Africa's Talking."""

    class Status(models.TextChoices):
        QUEUED    = "QUEUED",    "Queued"
        SENT      = "SENT",      "Sent"
        DELIVERED = "DELIVERED", "Delivered"
        FAILED    = "FAILED",    "Failed"

    recipient     = models.ForeignKey(
        "members.Member", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="sms_logs"
    )
    phone_number  = models.CharField(max_length=15)
    message       = models.TextField()
    template      = models.ForeignKey(
        NotificationTemplate, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="sms_logs"
    )

    # Africa's Talking response fields
    at_message_id   = models.CharField(max_length=100, blank=True, verbose_name="AT Message ID")
    at_status_code  = models.CharField(max_length=10, blank=True, verbose_name="AT Status Code")
    at_cost         = models.CharField(max_length=20, blank=True, verbose_name="AT Cost")
    at_network_code = models.CharField(max_length=20, blank=True, verbose_name="AT Network Code")

    status          = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    failure_reason  = models.TextField(blank=True)
    sent_at         = models.DateTimeField(auto_now_add=True)
    delivered_at    = models.DateTimeField(null=True, blank=True)

    triggered_by    = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="sms_sent"
    )

    class Meta:
        verbose_name        = "SMS Log"
        verbose_name_plural = "SMS Logs"
        ordering            = ["-sent_at"]

    def __str__(self):
        return f"SMS → {self.phone_number} [{self.status}] @ {self.sent_at:%Y-%m-%d %H:%M}"


class EmailLog(models.Model):
    """Log of every email dispatched via Gmail (App Password / SMTP)."""

    class Status(models.TextChoices):
        QUEUED  = "QUEUED",  "Queued"
        SENT    = "SENT",    "Sent"
        FAILED  = "FAILED",  "Failed"
        BOUNCED = "BOUNCED", "Bounced"

    recipient       = models.ForeignKey(
        "members.Member", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="email_logs"
    )
    to_email        = models.EmailField()
    cc              = models.TextField(blank=True, help_text="Comma-separated CC addresses.")
    subject         = models.CharField(max_length=250)
    body_html       = models.TextField(blank=True)
    body_text       = models.TextField(blank=True)
    template        = models.ForeignKey(
        NotificationTemplate, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="email_logs"
    )
    attachments     = models.JSONField(default=list, blank=True,
                                       help_text="List of file paths attached to the email.")

    status          = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED)
    failure_reason  = models.TextField(blank=True)
    message_id      = models.CharField(max_length=200, blank=True, help_text="SMTP Message-ID header.")
    sent_at         = models.DateTimeField(auto_now_add=True)

    triggered_by    = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="emails_sent"
    )

    class Meta:
        verbose_name        = "Email Log"
        verbose_name_plural = "Email Logs"
        ordering            = ["-sent_at"]

    def __str__(self):
        return f"Email → {self.to_email} [{self.status}] @ {self.sent_at:%Y-%m-%d %H:%M}"


class BulkNotificationBatch(models.Model):
    """Groups individual SMS/Email logs triggered in a single bulk-send operation."""

    class Channel(models.TextChoices):
        SMS   = "SMS",   "SMS"
        EMAIL = "EMAIL", "Email"

    label       = models.CharField(max_length=200)
    channel     = models.CharField(max_length=5, choices=Channel.choices)
    template    = models.ForeignKey(
        NotificationTemplate, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="batches"
    )
    total_sent  = models.PositiveIntegerField(default=0)
    total_failed = models.PositiveIntegerField(default=0)
    initiated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        related_name="notification_batches"
    )
    created_at  = models.DateTimeField(auto_now_add=True)

    # Generic reverse-link to individual logs
    sms_logs    = models.ManyToManyField(SMSLog, blank=True, related_name="batches")
    email_logs  = models.ManyToManyField(EmailLog, blank=True, related_name="batches")

    class Meta:
        verbose_name        = "Bulk Notification Batch"
        verbose_name_plural = "Bulk Notification Batches"
        ordering            = ["-created_at"]

    def __str__(self):
        return f"{self.label} [{self.channel}] – {self.total_sent} sent"