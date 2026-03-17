# notifications/service.py
# ─────────────────────────────────────────────────────────────────────────────
# Send service for SMS (Africa's Talking) and Email (Gmail SMTP).
#
# Public API
# ──────────
#   send_sms(phone, message, member=None, template=None, triggered_by=None)
#       → SMSLog
#
#   send_email(to_email, subject, body_text, body_html="", member=None,
#              template=None, triggered_by=None, cc=None, attachments=None)
#       → EmailLog
#
#   send_bulk_sms(members_qs, message, template=None, triggered_by=None,
#                 label="Bulk SMS")
#       → BulkNotificationBatch
#
#   send_bulk_email(members_qs, subject, body_text, body_html="",
#                   template=None, triggered_by=None, label="Bulk Email")
#       → BulkNotificationBatch
#
#   render_template(template, member)
#       → (subject, body) — substitutes {{ member_name }} etc.
#
# All functions write to the SMSLog / EmailLog tables regardless of success
# or failure, so the full history is always auditable.
#
# Settings required (set via environment variables):
#   AFRICASTALKING_USERNAME  — "sandbox" for testing
#   AFRICASTALKING_API_KEY   — from AT dashboard
#   AFRICASTALKING_SENDER    — sender name/short-code
#   EMAIL_HOST_USER          — Gmail address
#   EMAIL_HOST_PASSWORD      — Gmail App Password (not your account password)
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import logging
import re
from typing import Optional

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.utils import timezone

from .models import BulkNotificationBatch, EmailLog, NotificationTemplate, SMSLog

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Template rendering
# ─────────────────────────────────────────────────────────────────────────────

def render_template(template: NotificationTemplate, member) -> tuple[str, str]:
    """
    Substitute placeholders in a NotificationTemplate body.
    Returns (subject, rendered_body).

    Supported placeholders:
        {{ member_name }}      — member.user.get_full_name()
        {{ membership_number}} — member.membership_number
        {{ expiry_date }}      — member.membership_expiry (formatted)
        {{ category }}         — member.category.name
        {{ phone }}            — member.user.phone_number
        {{ email }}            — member.user.email
    """
    replacements = {
        "{{ member_name }}":       member.user.get_full_name(),
        "{{ membership_number }}": member.membership_number,
        "{{ expiry_date }}":       (
            member.membership_expiry.strftime("%d %B %Y")
            if member.membership_expiry else "N/A"
        ),
        "{{ category }}":          member.category.name if member.category else "",
        "{{ phone }}":             member.user.phone_number or "",
        "{{ email }}":             member.user.email or "",
    }

    body = template.body
    for placeholder, value in replacements.items():
        body = body.replace(placeholder, str(value))

    return template.subject, body


# ─────────────────────────────────────────────────────────────────────────────
# Africa's Talking SMS
# ─────────────────────────────────────────────────────────────────────────────

def _get_at_sms():
    """
    Initialise and return the Africa's Talking SMS gateway object.
    Raises ImportError with a clear message if the SDK is missing.
    """
    try:
        import africastalking
    except ImportError as exc:
        raise ImportError(
            "Africa's Talking SDK not installed. "
            "Run: pip install africastalking"
        ) from exc

    africastalking.initialize(
        username=settings.AFRICASTALKING_USERNAME,
        api_key=settings.AFRICASTALKING_API_KEY,
    )
    return africastalking.SMS


def _normalise_phone_for_at(raw: str) -> str:
    """
    Ensure phone is in +2547XXXXXXXX format (AT requires the + prefix).
    Accepts: 0712345678 / +254712345678 / 254712345678
    """
    phone = re.sub(r"[\s\-()]", "", raw)
    if phone.startswith("0") and len(phone) == 10:
        phone = "+254" + phone[1:]
    elif phone.startswith("254") and len(phone) == 12:
        phone = "+" + phone
    elif not phone.startswith("+"):
        phone = "+" + phone
    return phone


def send_sms(
    phone:        str,
    message:      str,
    member=None,
    template:     Optional[NotificationTemplate] = None,
    triggered_by=None,
) -> SMSLog:
    """
    Send a single SMS via Africa's Talking and create an SMSLog record.

    Args:
        phone:        Recipient phone number (any Kenyan format).
        message:      The message text to send.
        member:       Optional Member FK for the log record.
        template:     Optional NotificationTemplate FK for the log record.
        triggered_by: Optional User who triggered the send (for audit).

    Returns:
        SMSLog instance (check .status for SUCCESS / FAILED).
    """
    log = SMSLog.objects.create(
        recipient    = member,
        phone_number = phone,
        message      = message,
        template     = template,
        status       = SMSLog.Status.QUEUED,
        triggered_by = triggered_by,
    )

    try:
        sms     = _get_at_sms()
        at_phone = _normalise_phone_for_at(phone)
        sender  = getattr(settings, "AFRICASTALKING_SENDER", None) or None

        response = sms.send(
            message    = message,
            recipients = [at_phone],
            sender_id  = sender,
        )

        # AT returns a dict with SMSMessageData → Recipients list
        recipients = (
            response.get("SMSMessageData", {})
                    .get("Recipients", [{}])
        )
        result = recipients[0] if recipients else {}

        log.at_message_id   = result.get("messageId", "")
        log.at_status_code  = result.get("statusCode", "")
        log.at_cost         = result.get("cost", "")
        log.at_network_code = result.get("networkCode", "")

        status_code = str(result.get("statusCode", ""))
        log.status  = (
            SMSLog.Status.SENT
            if status_code == "101"
            else SMSLog.Status.FAILED
        )
        if log.status == SMSLog.Status.FAILED:
            log.failure_reason = result.get("status", "Unknown AT error")

        log.save(update_fields=[
            "at_message_id", "at_status_code", "at_cost",
            "at_network_code", "status", "failure_reason",
        ])
        logger.info("SMS sent → %s  status=%s  id=%s",
                    at_phone, log.status, log.at_message_id)

    except Exception as exc:
        log.status         = SMSLog.Status.FAILED
        log.failure_reason = str(exc)
        log.save(update_fields=["status", "failure_reason"])
        logger.exception("SMS failed → %s: %s", phone, exc)

    return log


# ─────────────────────────────────────────────────────────────────────────────
# Gmail Email
# ─────────────────────────────────────────────────────────────────────────────

def send_email(
    to_email:     str,
    subject:      str,
    body_text:    str,
    body_html:    str = "",
    member=None,
    template:     Optional[NotificationTemplate] = None,
    triggered_by=None,
    cc:           Optional[list[str]] = None,
    attachments:  Optional[list[str]] = None,
) -> EmailLog:
    """
    Send a single email via Django's configured SMTP backend (Gmail)
    and create an EmailLog record.

    Args:
        to_email:     Recipient email address.
        subject:      Email subject line.
        body_text:    Plain-text body (always included).
        body_html:    Optional HTML alternative (richer email clients use this).
        member:       Optional Member FK.
        template:     Optional NotificationTemplate FK.
        triggered_by: Optional User who triggered the send.
        cc:           Optional list of CC addresses.
        attachments:  Optional list of file paths to attach.

    Returns:
        EmailLog instance.
    """
    cc_str = ",".join(cc) if cc else ""

    log = EmailLog.objects.create(
        recipient    = member,
        to_email     = to_email,
        cc           = cc_str,
        subject      = subject,
        body_text    = body_text,
        body_html    = body_html,
        template     = template,
        attachments  = attachments or [],
        status       = EmailLog.Status.QUEUED,
        triggered_by = triggered_by,
    )

    try:
        from_email = settings.DEFAULT_FROM_EMAIL

        msg = EmailMultiAlternatives(
            subject    = subject,
            body       = body_text,
            from_email = from_email,
            to         = [to_email],
            cc         = cc or [],
        )

        if body_html:
            msg.attach_alternative(body_html, "text/html")

        # Attach files
        for file_path in (attachments or []):
            try:
                with open(file_path, "rb") as f:
                    import os
                    msg.attach(os.path.basename(file_path), f.read())
            except OSError as file_err:
                logger.warning("Could not attach file %s: %s", file_path, file_err)

        msg.send(fail_silently=False)

        # Extract SMTP Message-ID from the sent message
        message_id = getattr(msg, "extra_headers", {}).get("Message-ID", "")
        log.status     = EmailLog.Status.SENT
        log.message_id = message_id
        log.save(update_fields=["status", "message_id"])
        logger.info("Email sent → %s  subject=%r", to_email, subject)

    except Exception as exc:
        log.status         = EmailLog.Status.FAILED
        log.failure_reason = str(exc)
        log.save(update_fields=["status", "failure_reason"])
        logger.exception("Email failed → %s: %s", to_email, exc)

    return log


# ─────────────────────────────────────────────────────────────────────────────
# Bulk SMS
# ─────────────────────────────────────────────────────────────────────────────

def send_bulk_sms(
    members_qs,
    message:      str,
    template:     Optional[NotificationTemplate] = None,
    triggered_by=None,
    label:        str = "Bulk SMS",
) -> BulkNotificationBatch:
    """
    Send the same SMS to every member in members_qs.

    Args:
        members_qs:   QuerySet of members.Member (must have user.phone_number).
        message:      Message text. Use render_template() first if placeholders needed.
        template:     Optional NotificationTemplate to link in the batch.
        triggered_by: User who triggered the send.
        label:        Human-readable batch description for the admin.

    Returns:
        BulkNotificationBatch with aggregated sent/failed counts.
    """
    batch = BulkNotificationBatch.objects.create(
        label        = label,
        channel      = BulkNotificationBatch.Channel.SMS,
        template     = template,
        initiated_by = triggered_by,
    )

    sent_logs   = []
    total_sent  = 0
    total_failed = 0

    for member in members_qs.select_related("user"):
        phone = member.user.phone_number
        if not phone:
            logger.warning("Skipping bulk SMS for %s — no phone number", member.membership_number)
            total_failed += 1
            continue

        # Per-member render if template given and message is the raw template body
        msg = message
        if template:
            _, msg = render_template(template, member)

        log = send_sms(
            phone        = phone,
            message      = msg,
            member       = member,
            template     = template,
            triggered_by = triggered_by,
        )
        sent_logs.append(log)
        if log.status in (SMSLog.Status.SENT, SMSLog.Status.QUEUED):
            total_sent += 1
        else:
            total_failed += 1

    batch.sms_logs.set(sent_logs)
    batch.total_sent   = total_sent
    batch.total_failed = total_failed
    batch.save(update_fields=["total_sent", "total_failed"])

    logger.info("Bulk SMS batch=%d  sent=%d  failed=%d", batch.pk, total_sent, total_failed)
    return batch


# ─────────────────────────────────────────────────────────────────────────────
# Bulk Email
# ─────────────────────────────────────────────────────────────────────────────

def send_bulk_email(
    members_qs,
    subject:      str,
    body_text:    str,
    body_html:    str = "",
    template:     Optional[NotificationTemplate] = None,
    triggered_by=None,
    label:        str = "Bulk Email",
) -> BulkNotificationBatch:
    """
    Send an email to every member in members_qs.

    Args:
        members_qs:   QuerySet of members.Member.
        subject:      Email subject (may be overridden per-member by template).
        body_text:    Plain-text body.
        body_html:    Optional HTML body.
        template:     Optional NotificationTemplate for per-member rendering.
        triggered_by: User triggering the send.
        label:        Batch label.

    Returns:
        BulkNotificationBatch.
    """
    batch = BulkNotificationBatch.objects.create(
        label        = label,
        channel      = BulkNotificationBatch.Channel.EMAIL,
        template     = template,
        initiated_by = triggered_by,
    )

    email_logs   = []
    total_sent   = 0
    total_failed = 0

    for member in members_qs.select_related("user"):
        to_email = member.user.email
        if not to_email:
            logger.warning("Skipping bulk email for %s — no email", member.membership_number)
            total_failed += 1
            continue

        # Per-member render
        sub, body = subject, body_text
        if template:
            sub, body = render_template(template, member)

        log = send_email(
            to_email     = to_email,
            subject      = sub,
            body_text    = body,
            body_html    = body_html,
            member       = member,
            template     = template,
            triggered_by = triggered_by,
        )
        email_logs.append(log)
        if log.status in (EmailLog.Status.SENT, EmailLog.Status.QUEUED):
            total_sent += 1
        else:
            total_failed += 1

    batch.email_logs.set(email_logs)
    batch.total_sent   = total_sent
    batch.total_failed = total_failed
    batch.save(update_fields=["total_sent", "total_failed"])

    logger.info("Bulk Email batch=%d  sent=%d  failed=%d", batch.pk, total_sent, total_failed)
    return batch


# ─────────────────────────────────────────────────────────────────────────────
# Convenience shortcuts used by other apps
# ─────────────────────────────────────────────────────────────────────────────

def notify_member_renewal(member, triggered_by=None):
    """Send a renewal-confirmation SMS + email to a member after payment."""
    subject  = "KVA Membership Renewed"
    expiry   = (
        member.membership_expiry.strftime("%d %B %Y")
        if member.membership_expiry else "N/A"
    )
    body = (
        f"Dear {member.user.get_full_name()},\n\n"
        f"Your KVA membership has been renewed successfully.\n"
        f"Member No.: {member.membership_number}\n"
        f"Valid Until: {expiry}\n\n"
        f"Thank you for renewing your membership.\n\n"
        f"— Kenya Veterinary Association"
    )
    phone = member.user.phone_number
    if phone:
        sms_body = (
            f"KVA: Dear {member.user.first_name}, your membership is renewed. "
            f"Valid until {expiry}. Member No: {member.membership_number}."
        )
        send_sms(phone, sms_body, member=member, triggered_by=triggered_by)

    send_email(
        to_email     = member.user.email,
        subject      = subject,
        body_text    = body,
        member       = member,
        triggered_by = triggered_by,
    )


def notify_expiry_reminder(member, days_remaining: int, triggered_by=None):
    """Send an expiry reminder SMS + email to a member."""
    expiry  = member.membership_expiry.strftime("%d %B %Y")
    subject = f"KVA Membership Expiring in {days_remaining} Days"
    body = (
        f"Dear {member.user.get_full_name()},\n\n"
        f"Your KVA membership (No. {member.membership_number}) expires on {expiry}.\n"
        f"Please renew via the member portal to maintain active status.\n\n"
        f"Portal: {getattr(settings, 'SITE_URL', 'https://members.kva.or.ke')}\n\n"
        f"— Kenya Veterinary Association"
    )
    phone = member.user.phone_number
    if phone:
        sms_body = (
            f"KVA REMINDER: Your membership expires on {expiry}. "
            f"Renew now to avoid suspension. Member No: {member.membership_number}."
        )
        send_sms(phone, sms_body, member=member, triggered_by=triggered_by)

    send_email(
        to_email     = member.user.email,
        subject      = subject,
        body_text    = body,
        member       = member,
        triggered_by = triggered_by,
    )