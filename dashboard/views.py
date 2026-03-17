# dashboard/views.py
# ─────────────────────────────────────────────────────────────────────────────
# Admin/secretariat analytics dashboard.
#
# Views
# ─────
#   overview        — main KPI page (counts, recent activity)
#   chart_membership_trend    — JSON: monthly new members (12 months)
#   chart_payment_trend       — JSON: monthly revenue (12 months)
#   chart_membership_by_status — JSON: pie data for member status breakdown
#   chart_membership_by_cat   — JSON: bar data for members per category
#   audit_log_list            — paginated AuditLog table
# ─────────────────────────────────────────────────────────────────────────────

import json
import logging
from datetime import date, timedelta
from calendar import month_abbr

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from .models import AuditLog

logger = logging.getLogger(__name__)


# ─── Access guard ─────────────────────────────────────────────────────────────

def _require_staff(request):
    role = getattr(request.user, "role", None)
    return role in ("SUPER_ADMIN", "ADMIN", "SECRETARIAT", "AUDITOR")


# ─── Label helpers ────────────────────────────────────────────────────────────

def _last_12_month_labels():
    """Return list of 12 'Mon YYYY' strings ending at current month."""
    today  = date.today()
    labels = []
    for i in range(11, -1, -1):
        year  = (today.replace(day=1) - timedelta(days=1) * (i * 30)).year
        month = (today.replace(day=1) - timedelta(days=1) * (i * 30)).month
        labels.append(f"{month_abbr[month]} {year}")
    return labels


def _month_series(qs_annotated, value_field="count"):
    """
    Turn a TruncMonth-annotated QS into a 12-item list aligned to the last 12 months.
    qs_annotated rows must have {month: date, <value_field>: number}.
    """
    today = date.today()
    result = []
    for i in range(11, -1, -1):
        target = (today.replace(day=1) - timedelta(days=1) * (i * 30))
        # Find matching row
        val = 0
        for row in qs_annotated:
            m = row["month"]
            if hasattr(m, "date"):
                m = m.date()
            if m.year == target.year and m.month == target.month:
                val = row[value_field] or 0
                break
        result.append(val)
    return result


# ─────────────────────────────────────────────────────────────────────────────
# 1. Overview
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def overview(request):
    if not _require_staff(request):
        messages.error(request, "You do not have access to this section.")
        return redirect("members:dashboard")

    from members.models import Member
    from payments.models import Invoice, MpesaTransaction
    from voting.models import Election, Ballot

    today = date.today()

    # ── Member KPIs ──────────────────────────────────────────────────────────
    total_members    = Member.objects.count()
    active_members   = Member.objects.filter(status="ACTIVE").count()
    expired_members  = Member.objects.filter(status="EXPIRED").count()
    suspended_members = Member.objects.filter(status="SUSPENDED").count()
    expiring_30      = Member.objects.filter(
        membership_expiry__gte=today,
        membership_expiry__lte=today + timedelta(days=30),
        status="ACTIVE",
    ).count()
    new_this_month   = Member.objects.filter(
        user__date_joined__year=today.year,
        user__date_joined__month=today.month,
    ).count()

    # ── Revenue KPIs ─────────────────────────────────────────────────────────
    month_start = today.replace(day=1)
    rev_month   = Invoice.objects.filter(
        created_at__date__gte=month_start,
        status__in=["PAID", "PARTIAL"],
    ).aggregate(total=Sum("amount_paid"))["total"] or 0

    rev_total   = Invoice.objects.filter(
        status__in=["PAID", "PARTIAL"],
    ).aggregate(total=Sum("amount_paid"))["total"] or 0

    outstanding = Invoice.objects.filter(
        status__in=["PENDING", "PARTIAL", "OVERDUE"],
    ).aggregate(total=Sum("amount") - Sum("amount_paid"))["total"] or 0

    pending_invoices = Invoice.objects.filter(status__in=["PENDING", "OVERDUE"]).count()

    # ── Election KPIs ────────────────────────────────────────────────────────
    active_elections = Election.objects.filter(status="VOTING").count()
    ballots_issued   = Ballot.objects.count()
    ballots_cast     = Ballot.objects.filter(has_voted=True).count()
    turnout_pct = round(ballots_cast / ballots_issued * 100, 1) if ballots_issued else 0

    # ── Recent activity ──────────────────────────────────────────────────────
    recent_members = Member.objects.select_related("user", "category").order_by(
        "-user__date_joined"
    )[:8]

    recent_invoices = Invoice.objects.select_related("member__user").order_by(
        "-created_at"
    )[:8]

    recent_transactions = MpesaTransaction.objects.select_related(
        "member__user"
    ).filter(status="SUCCESS").order_by("-created_at")[:8]

    recent_logs = AuditLog.objects.select_related("user").order_by("-timestamp")[:15]

    return render(request, "dashboard/overview.html", {
        # Member
        "total_members":    total_members,
        "active_members":   active_members,
        "expired_members":  expired_members,
        "suspended_members": suspended_members,
        "expiring_30":      expiring_30,
        "new_this_month":   new_this_month,
        # Revenue
        "rev_month":        rev_month,
        "rev_total":        rev_total,
        "outstanding":      outstanding,
        "pending_invoices": pending_invoices,
        # Elections
        "active_elections": active_elections,
        "ballots_issued":   ballots_issued,
        "ballots_cast":     ballots_cast,
        "turnout_pct":      turnout_pct,
        # Lists
        "recent_members":      recent_members,
        "recent_invoices":     recent_invoices,
        "recent_transactions": recent_transactions,
        "recent_logs":         recent_logs,
    })


# ─────────────────────────────────────────────────────────────────────────────
# 2. Chart data endpoints — all return JSON consumed by Chart.js in the browser
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def chart_membership_trend(request):
    """Monthly new member registrations over the last 12 months."""
    if not _require_staff(request):
        return JsonResponse({}, status=403)

    from members.models import Member
    from django.contrib.auth import get_user_model
    User = get_user_model()

    qs = (
        User.objects
        .filter(role="MEMBER")
        .annotate(month=TruncMonth("date_joined"))
        .values("month")
        .annotate(count=Count("pk"))
        .order_by("month")
    )

    labels = _last_12_month_labels()
    data   = _month_series(qs, "count")

    return JsonResponse({
        "labels":   labels,
        "datasets": [{
            "label":           "New Members",
            "data":            data,
            "backgroundColor": "rgba(31,107,53,0.15)",
            "borderColor":     "#1F6B35",
            "borderWidth":     2,
            "fill":            True,
            "tension":         0.3,
        }]
    })


@login_required
def chart_payment_trend(request):
    """Monthly revenue collected (amount_paid) over the last 12 months."""
    if not _require_staff(request):
        return JsonResponse({}, status=403)

    from payments.models import Invoice

    qs = (
        Invoice.objects
        .filter(status__in=["PAID", "PARTIAL"])
        .annotate(month=TruncMonth("created_at"))
        .values("month")
        .annotate(count=Sum("amount_paid"))
        .order_by("month")
    )

    labels = _last_12_month_labels()
    data   = _month_series(qs, "count")

    return JsonResponse({
        "labels":   labels,
        "datasets": [{
            "label":           "Revenue (KES)",
            "data":            [float(d) for d in data],
            "backgroundColor": "rgba(200,150,12,0.15)",
            "borderColor":     "#C8960C",
            "borderWidth":     2,
            "fill":            True,
            "tension":         0.3,
        }]
    })


@login_required
def chart_membership_by_status(request):
    """Doughnut chart: count of members in each status."""
    if not _require_staff(request):
        return JsonResponse({}, status=403)

    from members.models import Member

    qs = (
        Member.objects
        .values("status")
        .annotate(count=Count("pk"))
        .order_by("status")
    )

    status_labels = {
        "ACTIVE": "Active", "INACTIVE": "Inactive",
        "EXPIRED": "Expired", "SUSPENDED": "Suspended",
    }
    colours = {
        "ACTIVE": "#1F6B35", "INACTIVE": "#6c757d",
        "EXPIRED": "#dc3545", "SUSPENDED": "#fd7e14",
    }

    labels = [status_labels.get(r["status"], r["status"]) for r in qs]
    data   = [r["count"] for r in qs]
    bg     = [colours.get(r["status"], "#adb5bd") for r in qs]

    return JsonResponse({
        "labels":   labels,
        "datasets": [{"data": data, "backgroundColor": bg, "borderWidth": 1}]
    })


@login_required
def chart_membership_by_category(request):
    """Bar chart: active member count per membership category."""
    if not _require_staff(request):
        return JsonResponse({}, status=403)

    from members.models import Member

    qs = (
        Member.objects
        .filter(status="ACTIVE")
        .values("category__name")
        .annotate(count=Count("pk"))
        .order_by("-count")
    )

    labels = [r["category__name"] or "Uncategorised" for r in qs]
    data   = [r["count"] for r in qs]

    return JsonResponse({
        "labels":   labels,
        "datasets": [{
            "label":           "Active Members",
            "data":            data,
            "backgroundColor": "#1F6B35",
            "borderRadius":    4,
        }]
    })


# ─────────────────────────────────────────────────────────────────────────────
# 3. Audit Log
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def audit_log_list(request):
    if not _require_staff(request):
        messages.error(request, "Permission denied.")
        return redirect("members:dashboard")

    qs = AuditLog.objects.select_related("user").order_by("-timestamp")

    # Filters
    action_filter = request.GET.get("action")
    user_filter   = request.GET.get("user")
    if action_filter:
        qs = qs.filter(action=action_filter)
    if user_filter:
        qs = qs.filter(user__email__icontains=user_filter)

    paginator = Paginator(qs, 50)
    page_obj  = paginator.get_page(request.GET.get("page"))

    return render(request, "dashboard/audit_log.html", {
        "page_obj":      page_obj,
        "action_choices": AuditLog.Action.choices,
        "action_filter":  action_filter,
        "user_filter":    user_filter,
    })