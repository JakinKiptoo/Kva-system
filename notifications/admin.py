from django.contrib import admin
from django.utils.html import format_html
from .models import NotificationTemplate, SMSLog, EmailLog, BulkNotificationBatch


@admin.register(NotificationTemplate)
class NotificationTemplateAdmin(admin.ModelAdmin):
    list_display  = ["name", "channel", "is_active", "created_at"]
    list_filter   = ["channel", "is_active"]
    search_fields = ["name", "subject", "body"]


@admin.register(SMSLog)
class SMSLogAdmin(admin.ModelAdmin):
    list_display  = [
        "phone_number", "recipient", "status", "at_message_id",
        "at_cost", "sent_at"
    ]
    list_filter   = ["status"]
    search_fields = ["phone_number", "recipient__membership_number", "at_message_id"]
    readonly_fields = [
        "at_message_id", "at_status_code", "at_cost", "at_network_code",
        "sent_at", "delivered_at"
    ]

    @admin.display(description="Status Badge")
    def status_badge(self, obj):
        colors = {
            "SENT": "green", "DELIVERED": "blue",
            "FAILED": "red", "QUEUED": "orange"
        }
        color = colors.get(obj.status, "grey")
        return format_html('<span style="color:{};font-weight:bold">{}</span>', color, obj.status)


@admin.register(EmailLog)
class EmailLogAdmin(admin.ModelAdmin):
    list_display  = ["to_email", "recipient", "subject", "status", "sent_at"]
    list_filter   = ["status"]
    search_fields = ["to_email", "subject", "recipient__membership_number"]
    readonly_fields = ["message_id", "sent_at"]


@admin.register(BulkNotificationBatch)
class BulkNotificationBatchAdmin(admin.ModelAdmin):
    list_display  = [
        "label", "channel", "total_sent", "total_failed", "initiated_by", "created_at"
    ]
    list_filter   = ["channel"]
    search_fields = ["label"]
    readonly_fields = ["total_sent", "total_failed", "created_at"]
    filter_horizontal = ["sms_logs", "email_logs"]