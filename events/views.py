# events/views.py
# ─────────────────────────────────────────────────────────────────────────────
# Member-facing event portal.
#
# Views
# ─────
#   event_list        — upcoming published events (filterable by category)
#   event_detail      — single event page with tickets and registration button
#   register_event    — POST: create TicketPurchase; redirect to invoice or confirm
#   my_tickets        — member's own purchases with status
#   cancel_ticket     — POST: cancel a PENDING purchase
#   checkin_landing   — secretariat QR check-in page (enter reference code)
#   process_checkin   — POST: mark attendance for a reference code
# ─────────────────────────────────────────────────────────────────────────────

import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from members.models import Member
from payments.models import Invoice
from .models import Attendance, Event, EventCategory, Ticket, TicketPurchase

logger = logging.getLogger(__name__)


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _get_member_or_403(request):
    try:
        return request.user.member_profile
    except Exception:
        raise PermissionDenied("This section is for registered members only.")


def _require_staff(request):
    role = getattr(request.user, "role", None)
    return role in ("SUPER_ADMIN", "ADMIN", "SECRETARIAT")


# ─────────────────────────────────────────────────────────────────────────────
# 1. Event Listing
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def event_list(request):
    """
    Upcoming and recent published events.
    Filterable by category via ?category=<pk>.

    Context:
        events          — paginated Event QS
        categories      — all active EventCategories for filter UI
        selected_cat    — currently selected category pk (int) or None
        member          — Member
    """
    member = _get_member_or_403(request)
    categories  = EventCategory.objects.filter(is_active=True).order_by("name")
    cat_filter  = request.GET.get("category")

    qs = (
        Event.objects
        .filter(status__in=[Event.Status.PUBLISHED, Event.Status.ONGOING])
        .select_related("category", "created_by")
        .prefetch_related("tickets")
        .order_by("start_datetime")
    )
    if cat_filter:
        qs = qs.filter(category_id=cat_filter)

    # Also show recently completed events (last 90 days)
    past_qs = (
        Event.objects
        .filter(
            status=Event.Status.COMPLETED,
            end_datetime__gte=timezone.now() - timezone.timedelta(days=90),
        )
        .select_related("category")
        .order_by("-start_datetime")[:6]
    )

    paginator   = Paginator(qs, 12)
    page_obj    = paginator.get_page(request.GET.get("page"))

    # Pre-load member's existing purchases for badge display
    purchase_map = {
        tp.ticket.event_id: tp
        for tp in TicketPurchase.objects.filter(
            member=member,
            ticket__event__in=qs,
        ).select_related("ticket__event")
    }

    return render(request, "events/event_list.html", {
        "member":       member,
        "page_obj":     page_obj,
        "categories":   categories,
        "selected_cat": int(cat_filter) if cat_filter and cat_filter.isdigit() else None,
        "past_events":  past_qs,
        "purchase_map": purchase_map,
    })


# ─────────────────────────────────────────────────────────────────────────────
# 2. Event Detail
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def event_detail(request, slug: str):
    """
    Full event page with tickets list and registration call-to-action.

    Context:
        event           — Event
        tickets         — active Ticket QS for this event
        member          — Member
        my_purchase     — TicketPurchase or None (member's existing purchase)
        seats_remaining — int or None (unlimited)
    """
    member = _get_member_or_403(request)
    event  = get_object_or_404(Event, slug=slug)

    if event.status not in (Event.Status.PUBLISHED, Event.Status.ONGOING):
        messages.warning(request, "This event is not currently open for registration.")
        return redirect("events:event-list")

    tickets = event.tickets.filter(is_active=True).order_by("price")

    my_purchase = TicketPurchase.objects.filter(
        member=member, ticket__event=event
    ).select_related("ticket", "invoice").first()

    return render(request, "events/event_detail.html", {
        "event":           event,
        "tickets":         tickets,
        "member":          member,
        "my_purchase":     my_purchase,
        "seats_remaining": event.seats_remaining,
    })


# ─────────────────────────────────────────────────────────────────────────────
# 3. Register for Event
# ─────────────────────────────────────────────────────────────────────────────

@login_required
@require_POST
def register_event(request, slug: str):
    """
    POST /events/<slug>/register/

    Creates a TicketPurchase:
      - Free tickets → confirmed immediately, redirect to my-tickets.
      - Paid tickets → create Invoice, redirect to invoice payment page.
    """
    member = _get_member_or_403(request)
    event  = get_object_or_404(Event, slug=slug)
    ticket_id = request.POST.get("ticket_id")

    ticket = get_object_or_404(Ticket, pk=ticket_id, event=event, is_active=True)

    # Guard: already registered
    if TicketPurchase.objects.filter(member=member, ticket__event=event).exists():
        messages.info(request, "You are already registered for this event.")
        return redirect("events:my-tickets")

    try:
        with transaction.atomic():
            purchase = TicketPurchase(ticket=ticket, member=member)
            purchase.full_clean()  # runs TicketPurchase.clean() — capacity + window checks

            if ticket.is_free:
                purchase.status = TicketPurchase.PurchaseStatus.CONFIRMED
                purchase.confirmed_at = timezone.now()
                purchase.save()
                messages.success(
                    request,
                    f"You are registered for {event.title}! "
                    f"Your reference is {purchase.reference_code}."
                )
                logger.info(
                    "FREE_TICKET  member=%s  event=%s  ref=%s",
                    member.membership_number, event.pk, purchase.reference_code,
                )
                return redirect("events:my-tickets")

            else:
                # Create invoice first, then link to purchase
                invoice = Invoice.objects.create(
                    member       = member,
                    invoice_type = Invoice.InvoiceType.CPD,
                    amount       = ticket.price,
                    due_date     = event.start_datetime.date(),
                    description  = f"Ticket: {ticket.name} — {event.title}",
                )
                purchase.invoice = invoice
                purchase.save()
                messages.info(
                    request,
                    f"Registration initiated. Please pay KES {ticket.price} to confirm your place."
                )
                logger.info(
                    "PAID_TICKET_PENDING  member=%s  event=%s  invoice=%s",
                    member.membership_number, event.pk, invoice.invoice_number,
                )
                return redirect("payments:invoice-detail", invoice.pk)

    except ValidationError as exc:
        messages.error(request, f"Registration failed: {exc.message}")
        return redirect("events:event-detail", slug=slug)
    except Exception as exc:
        messages.error(request, "An unexpected error occurred. Please try again.")
        logger.exception("register_event failed: member=%s event=%s", member.pk, event.pk)
        return redirect("events:event-detail", slug=slug)


# ─────────────────────────────────────────────────────────────────────────────
# 4. My Tickets
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def my_tickets(request):
    """
    Member's own ticket purchases — upcoming and past.

    Context:
        member          — Member
        upcoming        — confirmed purchases for future events
        past            — confirmed purchases for past events
        pending         — purchases still awaiting payment
    """
    member = _get_member_or_403(request)

    purchases = (
        TicketPurchase.objects
        .filter(member=member)
        .select_related("ticket__event__category", "invoice")
        .order_by("-purchased_at")
    )

    now = timezone.now()
    upcoming = [p for p in purchases
                if p.status == TicketPurchase.PurchaseStatus.CONFIRMED
                and p.ticket.event.start_datetime >= now]
    past     = [p for p in purchases
                if p.status == TicketPurchase.PurchaseStatus.CONFIRMED
                and p.ticket.event.start_datetime < now]
    pending  = [p for p in purchases
                if p.status == TicketPurchase.PurchaseStatus.PENDING]

    return render(request, "events/my_tickets.html", {
        "member":   member,
        "upcoming": upcoming,
        "past":     past,
        "pending":  pending,
    })


# ─────────────────────────────────────────────────────────────────────────────
# 5. Cancel Ticket
# ─────────────────────────────────────────────────────────────────────────────

@login_required
@require_POST
def cancel_ticket(request, purchase_id: int):
    """POST: cancel a PENDING ticket purchase (before payment)."""
    member   = _get_member_or_403(request)
    purchase = get_object_or_404(TicketPurchase, pk=purchase_id, member=member)

    if purchase.status != TicketPurchase.PurchaseStatus.PENDING:
        messages.warning(
            request,
            "Only pending (unpaid) registrations can be cancelled. "
            "For confirmed ticket refunds, please contact the secretariat."
        )
        return redirect("events:my-tickets")

    purchase.cancel()
    messages.success(request, f"Registration {purchase.reference_code} has been cancelled.")
    return redirect("events:my-tickets")


# ─────────────────────────────────────────────────────────────────────────────
# 6. Secretariat Check-in
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def checkin_landing(request, slug: str):
    """
    Secretariat / admin check-in desk for an event.
    Displays a form to enter a reference code or member number.
    Shows a list of today's check-ins so far.
    """
    if not _require_staff(request):
        messages.error(request, "Only secretariat staff can access the check-in desk.")
        return redirect("events:event-list")

    event       = get_object_or_404(Event, slug=slug)
    attendances = (
        event.attendances
        .select_related("member__user", "checked_in_by")
        .order_by("-checked_in_at")
    )

    return render(request, "events/checkin.html", {
        "event":       event,
        "attendances": attendances,
        "total":       attendances.count(),
    })


@login_required
@require_POST
def process_checkin(request, slug: str):
    """
    POST: look up a purchase by reference code or member number,
    verify it is CONFIRMED, and create an Attendance record.
    Returns JSON so the check-in desk can stay on the same page.
    """
    from django.http import JsonResponse

    if not _require_staff(request):
        return JsonResponse({"ok": False, "error": "Permission denied."}, status=403)

    event = get_object_or_404(Event, slug=slug)
    code  = request.POST.get("code", "").strip().upper()

    if not code:
        return JsonResponse({"ok": False, "error": "Please enter a reference code or member number."})

    # Try reference code first, then membership number
    purchase = (
        TicketPurchase.objects
        .filter(reference_code=code, ticket__event=event)
        .select_related("member__user", "ticket")
        .first()
    )
    if not purchase:
        # Try membership number
        try:
            member   = Member.objects.get(membership_number=code)
            purchase = (
                TicketPurchase.objects
                .filter(member=member, ticket__event=event)
                .select_related("member__user", "ticket")
                .first()
            )
        except Member.DoesNotExist:
            pass

    if not purchase:
        return JsonResponse({"ok": False, "error": f"No registration found for code: {code}"})

    if purchase.status != TicketPurchase.PurchaseStatus.CONFIRMED:
        return JsonResponse({
            "ok": False,
            "error": f"Registration {purchase.reference_code} is {purchase.get_status_display()} — not confirmed."
        })

    # Already checked in?
    if Attendance.objects.filter(event=event, member=purchase.member).exists():
        return JsonResponse({
            "ok": False,
            "error": f"{purchase.member.user.get_full_name()} is already checked in.",
            "already_in": True,
        })

    att = Attendance.objects.create(
        event            = event,
        member           = purchase.member,
        ticket_purchase  = purchase,
        check_in_method  = Attendance.CheckInMethod.MANUAL,
        checked_in_by    = request.user,
    )
    logger.info(
        "CHECKIN  event=%s  member=%s  by=%s",
        event.pk, purchase.member.membership_number, request.user.email
    )
    return JsonResponse({
        "ok":        True,
        "name":      purchase.member.user.get_full_name(),
        "member_no": purchase.member.membership_number,
        "ref":       purchase.reference_code,
        "ticket":    purchase.ticket.name,
        "time":      att.checked_in_at.strftime("%H:%M"),
    })