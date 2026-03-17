# members/views.py
# ─────────────────────────────────────────────────────────────────────────────
# Member Self-Service Portal views.
#
# All views are login-required. Non-member users (staff, auditors) are
# redirected with an error — the portal is exclusively for members.
#
# Each view follows the pattern:
#   1. Fetch the Member profile for the logged-in user
#   2. Do work (read / validate / save)
#   3. Return an HttpResponse / redirect
#
# Templates are in templates/members/portal/ — create them to match the
# context variables documented in each view's docstring.
# ─────────────────────────────────────────────────────────────────────────────

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Member, MemberDocument


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

class _StaffRedirect(Exception):
    """Sentinel raised by _get_member_or_403 when a non-member hits a portal view."""
    pass


def _get_member_or_403(request) -> Member:
    """
    Return the Member profile for the logged-in user.

    Staff/admin accounts (SUPER_ADMIN, ADMIN, SECRETARIAT, AUDITOR) may not
    have a Member profile.  Instead of a bare 403, raise _StaffRedirect so
    each view can redirect them somewhere sensible.
    """
    try:
        return request.user.member_profile
    except Exception:
        raise _StaffRedirect()


# ─────────────────────────────────────────────────────────────────────────────
# 1. Member Dashboard (portal home)
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def portal_dashboard(request):
    """
    Portal landing page — a summary card for the logged-in member.

    Template: members/portal/dashboard.html
    Context:
        member          — Member instance
        recent_invoices — last 5 invoices
        recent_sms      — last 5 SMS logs
        recent_emails   — last 5 email logs
        upcoming_events — next 3 published events the member has a ticket for
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        from django.contrib import messages as _m
        _m.info(request, "Staff accounts use the admin panel or dashboard — not the member portal.")
        return redirect("/dashboard/")


    recent_invoices = member.invoices.order_by("-created_at")[:5]
    recent_sms      = member.sms_logs.order_by("-sent_at")[:5]
    recent_emails   = member.email_logs.order_by("-sent_at")[:5]

    # Upcoming events with a confirmed ticket purchase
    try:
        from django.utils import timezone
        from events.models import Event
        upcoming_events = (
            Event.objects
            .filter(
                tickets__purchases__member=member,
                tickets__purchases__status="CONFIRMED",
                start_datetime__gte=timezone.now(),
                status="PUBLISHED",
            )
            .distinct()
            .order_by("start_datetime")[:3]
        )
    except Exception:
        upcoming_events = []

    context = {
        "member":          member,
        "recent_invoices": recent_invoices,
        "recent_sms":      recent_sms,
        "recent_emails":   recent_emails,
        "upcoming_events": upcoming_events,
    }
    return render(request, "members/portal/dashboard.html", context)


# ─────────────────────────────────────────────────────────────────────────────
# 2. Member Profile (read-only view)
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def member_profile(request):
    """
    Display the member's full profile — bio, category, status, and expiry.

    Template: members/portal/profile.html
    Context:
        member  — Member instance
        user    — linked User instance
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        from django.contrib import messages as _m
        _m.info(request, "Staff accounts use the admin panel or dashboard — not the member portal.")
        return redirect("/dashboard/")

    context = {
        "member": member,
        "user":   request.user,
    }
    return render(request, "members/portal/profile.html", context)


# ─────────────────────────────────────────────────────────────────────────────
# 3. Update Bio (editable profile fields)
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def update_bio(request):
    """
    Allow the member to update their editable bio fields.
    Sensitive fields (membership_number, category, status, expiry) are read-only here.

    GET  → renders the pre-filled form
    POST → validates and saves; redirects to profile on success

    Template: members/portal/update_bio.html
    Context:
        member       — Member instance
        member_form  — MemberBioForm instance  (create in members/forms.py)
        user_form    — UserContactForm instance (create in members/forms.py)
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        from django.contrib import messages as _m
        _m.info(request, "Staff accounts use the admin panel or dashboard — not the member portal.")
        return redirect("/dashboard/")


    from .forms import MemberBioForm, UserContactForm

    if request.method == "POST":
        member_form = MemberBioForm(request.POST, request.FILES, instance=member)
        user_form   = UserContactForm(request.POST, instance=request.user)

        if member_form.is_valid() and user_form.is_valid():
            member_form.save()
            user_form.save()
            messages.success(request, "Your profile has been updated successfully.")
            return redirect("members:profile")
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        member_form = MemberBioForm(instance=member)
        user_form   = UserContactForm(instance=request.user)

    context = {
        "member":      member,
        "member_form": member_form,
        "user_form":   user_form,
    }
    return render(request, "members/portal/update_bio.html", context)


# ─────────────────────────────────────────────────────────────────────────────
# 4. Payment Statements
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def payment_statements(request):
    """
    Display all invoices for the logged-in member, with their M-Pesa transaction
    history and links to download receipts.

    Template: members/portal/statements.html
    Context:
        member   — Member instance
        invoices — QuerySet of Invoice with prefetched transactions and receipt
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        from django.contrib import messages as _m
        _m.info(request, "Staff accounts use the admin panel or dashboard — not the member portal.")
        return redirect("/dashboard/")


    invoices = (
        member.invoices
        .prefetch_related("mpesa_transactions", "receipt")
        .order_by("-created_at")
    )

    context = {
        "member":   member,
        "invoices": invoices,
    }
    return render(request, "members/portal/statements.html", context)


# ─────────────────────────────────────────────────────────────────────────────
# 5. Download Receipt
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def download_receipt(request, receipt_number: str):
    """
    Serve or generate a PDF receipt for a given receipt number.
    Only the owning member may download their own receipt.

    URL: /members/portal/receipts/<receipt_number>/download/

    If the PDF file already exists on disk it is served directly.
    Otherwise the reports service generates it on-the-fly.

    Template: None — returns a PDF file download.
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        from django.contrib import messages as _m
        _m.info(request, "Staff accounts use the admin panel or dashboard — not the member portal.")
        return redirect("/dashboard/")


    from payments.models import PaymentReceipt
    receipt = get_object_or_404(PaymentReceipt, receipt_number=receipt_number)

    # Security — ensure this receipt belongs to the requesting member
    if receipt.invoice.member != member:
        raise PermissionDenied("You do not have permission to download this receipt.")

    # Serve stored PDF if it exists
    if receipt.pdf_file:
        with receipt.pdf_file.open("rb") as f:
            response = HttpResponse(f.read(), content_type="application/pdf")
            response["Content-Disposition"] = (
                f'attachment; filename="receipt_{receipt_number}.pdf"'
            )
            return response

    # Generate on-the-fly using the reports service
    try:
        from reports.services import generate_payment_summary_pdf
        # For now, generate the member's full statement as a fallback receipt
        buf = generate_payment_summary_pdf()
        response = HttpResponse(buf.getvalue(), content_type="application/pdf")
        response["Content-Disposition"] = (
            f'attachment; filename="receipt_{receipt_number}.pdf"'
        )
        return response
    except Exception:
        messages.error(request, "Receipt could not be generated. Please contact the secretariat.")
        return redirect("members:statements")


# ─────────────────────────────────────────────────────────────────────────────
# 6. Official Communications & Notices
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def communications(request):
    """
    Show the member's SMS and email history — KVA official communications.

    Template: members/portal/communications.html
    Context:
        member      — Member instance
        sms_logs    — All SMSLog records for the member
        email_logs  — All EmailLog records for the member
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        from django.contrib import messages as _m
        _m.info(request, "Staff accounts use the admin panel or dashboard — not the member portal.")
        return redirect("/dashboard/")


    sms_logs   = member.sms_logs.order_by("-sent_at")
    email_logs = member.email_logs.order_by("-sent_at")

    context = {
        "member":     member,
        "sms_logs":   sms_logs,
        "email_logs": email_logs,
    }
    return render(request, "members/portal/communications.html", context)


# ─────────────────────────────────────────────────────────────────────────────
# 7. Membership Card / Status
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def membership_status(request):
    """
    Show a digital membership card with QR code and current status/expiry.

    Template: members/portal/membership_status.html
    Context:
        member           — Member instance
        days_until_expiry — int or None
        is_expired        — bool
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        from django.contrib import messages as _m
        _m.info(request, "Staff accounts use the admin panel or dashboard — not the member portal.")
        return redirect("/dashboard/")


    context = {
        "member":            member,
        "days_until_expiry": member.days_until_expiry,
        "is_expired":        member.is_expired,
    }
    return render(request, "members/portal/membership_status.html", context)


# ─────────────────────────────────────────────────────────────────────────────
# 7. Document Upload
# ─────────────────────────────────────────────────────────────────────────────

@login_required
@require_POST
def upload_document(request):
    """
    POST /members/portal/documents/upload/
    Upload a supporting document for the logged-in member.
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        return redirect("/dashboard/")

    doc_type = request.POST.get("doc_type", MemberDocument.DocType.OTHER)
    title    = request.POST.get("title", "").strip()
    file     = request.FILES.get("file")

    if not title:
        messages.error(request, "Please provide a document title.")
        return redirect("members:profile")
    if not file:
        messages.error(request, "Please select a file to upload.")
        return redirect("members:profile")

    doc = MemberDocument(
        member      = member,
        doc_type    = doc_type,
        title       = title,
        file        = file,
        uploaded_by = request.user,
    )
    try:
        doc.full_clean()
        doc.save()
        messages.success(request, f"Document '{title}' uploaded successfully.")
    except Exception as exc:
        messages.error(request, f"Upload failed: {exc}")

    return redirect("members:profile")


@login_required
@require_POST
def delete_document(request, doc_id: int):
    """
    POST /members/portal/documents/<doc_id>/delete/
    Delete a document owned by the logged-in member.
    """
    try:
        member = _get_member_or_403(request)
    except _StaffRedirect:
        return redirect("/dashboard/")

    doc = get_object_or_404(MemberDocument, pk=doc_id, member=member)
    doc.file.delete(save=False)   # remove file from disk
    doc.delete()
    messages.success(request, "Document deleted.")
    return redirect("members:profile")