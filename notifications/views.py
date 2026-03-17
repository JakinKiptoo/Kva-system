# notifications/views.py
# ─────────────────────────────────────────────────────────────────────────────
# Secretariat-facing notification management.
#
# Views
# ─────
#   notification_dashboard  — overview: recent SMS/email logs, quick-send form
#   send_sms_view           — POST: send SMS to one or many members
#   send_email_view         — POST: send email to one or many members
#   batch_list              — history of all bulk batches
#   batch_detail            — individual batch with per-recipient status
#   sms_delivery_webhook    — POST: Africa's Talking delivery report callback
#
# Access: login_required + secretariat/admin role on all write views.
# ─────────────────────────────────────────────────────────────────────────────

import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from members.models import Member
from .models import BulkNotificationBatch, EmailLog, NotificationTemplate, SMSLog
from .service import send_bulk_email, send_bulk_sms, send_email, send_sms

logger = logging.getLogger(__name__)


# ─── Access helper ────────────────────────────────────────────────────────────

def _require_staff(request):
    """Return True if the user may send notifications; else False."""
    role = getattr(request.user, "role", None)
    return role in ("SUPER_ADMIN", "ADMIN", "SECRETARIAT")


# ─────────────────────────────────────────────────────────────────────────────
# 1. Notification Dashboard
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def notification_dashboard(request):
    if not _require_staff(request):
        messages.error(request, "You do not have permission to access this section.")
        return redirect("members:dashboard")

    recent_sms    = SMSLog.objects.select_related("recipient__user").order_by("-sent_at")[:20]
    recent_emails = EmailLog.objects.select_related("recipient__user").order_by("-sent_at")[:20]
    recent_batches = BulkNotificationBatch.objects.select_related("initiated_by").order_by("-created_at")[:10]
    templates     = NotificationTemplate.objects.filter(is_active=True)

    sms_sent_count   = SMSLog.objects.filter(status=SMSLog.Status.SENT).count()
    sms_failed_count = SMSLog.objects.filter(status=SMSLog.Status.FAILED).count()
    email_sent_count = EmailLog.objects.filter(status=EmailLog.Status.SENT).count()

    return render(request, "notifications/dashboard.html", {
        "recent_sms":      recent_sms,
        "recent_emails":   recent_emails,
        "recent_batches":  recent_batches,
        "templates":       templates,
        "sms_sent":        sms_sent_count,
        "sms_failed":      sms_failed_count,
        "email_sent":      email_sent_count,
    })


# ─────────────────────────────────────────────────────────────────────────────
# 2. Send SMS
# ─────────────────────────────────────────────────────────────────────────────

@login_required
@require_POST
def send_sms_view(request):
    if not _require_staff(request):
        return JsonResponse({"ok": False, "error": "Permission denied."}, status=403)

    mode        = request.POST.get("mode", "single")   # "single" | "bulk"
    message     = request.POST.get("message", "").strip()
    template_id = request.POST.get("template_id")

    if not message:
        messages.error(request, "Message body cannot be empty.")
        return redirect("notifications:dashboard")

    template = None
    if template_id:
        try:
            template = NotificationTemplate.objects.get(pk=template_id, is_active=True)
        except NotificationTemplate.DoesNotExist:
            pass

    if mode == "single":
        phone = request.POST.get("phone", "").strip()
        if not phone:
            messages.error(request, "Phone number is required for single SMS.")
            return redirect("notifications:dashboard")
        member_id = request.POST.get("member_id")
        member = None
        if member_id:
            try:
                member = Member.objects.get(pk=member_id)
            except Member.DoesNotExist:
                pass
        log = send_sms(
            phone        = phone,
            message      = message,
            member       = member,
            template     = template,
            triggered_by = request.user,
        )
        if log.status in (SMSLog.Status.SENT, SMSLog.Status.QUEUED):
            messages.success(request, f"SMS sent to {phone}.")
        else:
            messages.error(request, f"SMS failed: {log.failure_reason}")

    else:  # bulk
        filter_status   = request.POST.get("filter_status")   # e.g. "ACTIVE"
        filter_category = request.POST.get("filter_category")
        label           = request.POST.get("label", "Bulk SMS")

        qs = Member.objects.select_related("user", "category")
        if filter_status:
            qs = qs.filter(status=filter_status)
        if filter_category:
            qs = qs.filter(category_id=filter_category)

        batch = send_bulk_sms(
            members_qs   = qs,
            message      = message,
            template     = template,
            triggered_by = request.user,
            label        = label,
        )
        messages.success(
            request,
            f"Bulk SMS dispatched — {batch.total_sent} sent, {batch.total_failed} failed."
        )

    return redirect("notifications:dashboard")


# ─────────────────────────────────────────────────────────────────────────────
# 3. Send Email
# ─────────────────────────────────────────────────────────────────────────────

@login_required
@require_POST
def send_email_view(request):
    if not _require_staff(request):
        return JsonResponse({"ok": False, "error": "Permission denied."}, status=403)

    mode        = request.POST.get("mode", "single")
    subject     = request.POST.get("subject", "").strip()
    body_text   = request.POST.get("body_text", "").strip()
    template_id = request.POST.get("template_id")

    if not subject or not body_text:
        messages.error(request, "Subject and message body are required.")
        return redirect("notifications:dashboard")

    template = None
    if template_id:
        try:
            template = NotificationTemplate.objects.get(pk=template_id, is_active=True)
        except NotificationTemplate.DoesNotExist:
            pass

    if mode == "single":
        to_email  = request.POST.get("to_email", "").strip()
        member_id = request.POST.get("member_id")
        if not to_email:
            messages.error(request, "Recipient email is required.")
            return redirect("notifications:dashboard")
        member = None
        if member_id:
            try:
                member = Member.objects.get(pk=member_id)
            except Member.DoesNotExist:
                pass
        log = send_email(
            to_email     = to_email,
            subject      = subject,
            body_text    = body_text,
            member       = member,
            template     = template,
            triggered_by = request.user,
        )
        if log.status in (EmailLog.Status.SENT, EmailLog.Status.QUEUED):
            messages.success(request, f"Email sent to {to_email}.")
        else:
            messages.error(request, f"Email failed: {log.failure_reason}")

    else:  # bulk
        filter_status   = request.POST.get("filter_status")
        filter_category = request.POST.get("filter_category")
        label           = request.POST.get("label", "Bulk Email")

        qs = Member.objects.select_related("user", "category")
        if filter_status:
            qs = qs.filter(status=filter_status)
        if filter_category:
            qs = qs.filter(category_id=filter_category)

        batch = send_bulk_email(
            members_qs   = qs,
            subject      = subject,
            body_text    = body_text,
            template     = template,
            triggered_by = request.user,
            label        = label,
        )
        messages.success(
            request,
            f"Bulk email dispatched — {batch.total_sent} sent, {batch.total_failed} failed."
        )

    return redirect("notifications:dashboard")


# ─────────────────────────────────────────────────────────────────────────────
# 4. Batch History
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def batch_list(request):
    if not _require_staff(request):
        messages.error(request, "Permission denied.")
        return redirect("members:dashboard")

    batches = BulkNotificationBatch.objects.select_related(
        "template", "initiated_by"
    ).order_by("-created_at")
    paginator = Paginator(batches, 25)
    page      = paginator.get_page(request.GET.get("page"))

    return render(request, "notifications/batch_list.html", {"page_obj": page})


@login_required
def batch_detail(request, batch_id: int):
    if not _require_staff(request):
        messages.error(request, "Permission denied.")
        return redirect("members:dashboard")

    batch = get_object_or_404(BulkNotificationBatch, pk=batch_id)
    sms_logs    = batch.sms_logs.select_related("recipient__user").order_by("-sent_at")
    email_logs  = batch.email_logs.select_related("recipient__user").order_by("-sent_at")

    return render(request, "notifications/batch_detail.html", {
        "batch":      batch,
        "sms_logs":   sms_logs,
        "email_logs": email_logs,
    })


# ─────────────────────────────────────────────────────────────────────────────
# 5. Africa's Talking Delivery Webhook
# ─────────────────────────────────────────────────────────────────────────────

@csrf_exempt
@require_POST
def sms_delivery_webhook(request):
    """
    Africa's Talking calls this URL with delivery receipts.
    Updates SMSLog.status to DELIVERED when AT confirms.

    AT POSTs form-encoded fields: id, status, phoneNumber, networkCode, failureReason.
    """
    at_message_id = request.POST.get("id", "")
    at_status     = request.POST.get("status", "").upper()  # "Success", "Failed", etc.
    failure_reason = request.POST.get("failureReason", "")

    if not at_message_id:
        return JsonResponse({"ok": False}, status=400)

    try:
        log = SMSLog.objects.get(at_message_id=at_message_id)
        if at_status in ("SUCCESS", "DELIVRD", "DELIVERED"):
            log.status       = SMSLog.Status.DELIVERED
            log.delivered_at = __import__("django.utils.timezone", fromlist=["now"]).timezone.now()
        elif at_status in ("FAILED", "REJECTED"):
            log.status         = SMSLog.Status.FAILED
            log.failure_reason = failure_reason
        log.save(update_fields=["status", "delivered_at", "failure_reason"])
        logger.info("AT delivery webhook: id=%s status=%s", at_message_id, at_status)
    except SMSLog.DoesNotExist:
        logger.warning("AT delivery webhook: unknown message id=%s", at_message_id)

    return JsonResponse({"ok": True})