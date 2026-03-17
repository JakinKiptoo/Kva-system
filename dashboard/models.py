from django.db import models
from django.conf import settings


class AuditLog(models.Model):
    """System-wide audit trail for admin/secretariat actions."""

    class Action(models.TextChoices):
        CREATE   = "CREATE",   "Created"
        UPDATE   = "UPDATE",   "Updated"
        DELETE   = "DELETE",   "Deleted"
        LOGIN    = "LOGIN",    "Logged In"
        LOGOUT   = "LOGOUT",   "Logged Out"
        EXPORT   = "EXPORT",   "Exported Data"
        APPROVE  = "APPROVE",  "Approved"
        REJECT   = "REJECT",   "Rejected"

    user         = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="audit_logs"
    )
    action       = models.CharField(max_length=10, choices=Action.choices)
    model_name   = models.CharField(max_length=100, blank=True)
    object_id    = models.CharField(max_length=50, blank=True)
    object_repr  = models.CharField(max_length=250, blank=True)
    description  = models.TextField(blank=True)
    ip_address   = models.GenericIPAddressField(null=True, blank=True)
    timestamp    = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name        = "Audit Log"
        verbose_name_plural = "Audit Logs"
        ordering            = ["-timestamp"]

    def __str__(self):
        return f"[{self.action}] {self.user} on {self.model_name}({self.object_id}) @ {self.timestamp:%Y-%m-%d %H:%M}"