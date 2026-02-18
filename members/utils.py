from django.core.mail import send_mail
from django.conf import settings


def send_notification_email(subject, message, recipients):
    """
    Send an email notification to one or more recipients.
    """
    if isinstance(recipients, str):
        recipients = [recipients]

    return send_mail(
        subject=subject,
        message=message,
        from_email=settings.EMAIL_HOST_USER,
        recipient_list=recipients,
        fail_silently=False,
    )
