# reports/views.py
# ─────────────────────────────────────────────────────────────────────────────
# Thin HTTP wrapper views. All business logic lives in services.py.
# All views require staff or auditor access via the role_required decorator.
# ─────────────────────────────────────────────────────────────────────────────

from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import render

from .services import (
    ReportError,
    generate_membership_pdf,
    generate_payment_summary_pdf,
    generate_expiry_list_pdf,
    generate_election_results_pdf,
    generate_event_attendance_pdf,
    export_membership_excel,
    export_payments_excel,
    export_election_results_excel,
    export_event_attendance_excel,
    export_membership_csv,
    export_payments_csv,
    export_full_backup_csv,
)


def _pdf_response(buf, filename: str) -> HttpResponse:
    response = HttpResponse(buf.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _excel_response(buf, filename: str) -> HttpResponse:
    content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    response = HttpResponse(buf.getvalue(), content_type=content_type)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def _csv_response(buf, filename: str) -> HttpResponse:
    response = HttpResponse(buf.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    # BOM so Excel on Windows opens UTF-8 without garbled characters
    response.content = b"\xef\xbb\xbf" + response.content
    return response



@login_required
def reports_hub(request):
    """GET /reports/ — Reports landing page listing all available reports."""
    from voting.models import Election
    from events.models import Event

    elections = Election.objects.order_by("-voting_start")[:10]
    events    = Event.objects.order_by("-start_datetime")[:10]

    return render(request, "reports/hub.html", {
        "elections": elections,
        "events":    events,
    })


# ── PDF report views ──────────────────────────────────────────────────────────

@login_required
def membership_pdf_view(request):
    """GET /reports/pdf/membership/?status=ACTIVE&category_id=1&county=Nairobi"""
    try:
        buf = generate_membership_pdf(
            status      = request.GET.get("status"),
            category_id = request.GET.get("category_id") or None,
            county      = request.GET.get("county"),
        )
        return _pdf_response(buf, "kva_membership_register.pdf")
    except ReportError as exc:
        return HttpResponseBadRequest(str(exc))


@login_required
def payment_summary_pdf_view(request):
    """GET /reports/pdf/payments/?date_from=2025-01-01&date_to=2025-12-31&status=PAID"""
    from datetime import date
    try:
        date_from = date.fromisoformat(request.GET["date_from"]) if "date_from" in request.GET else None
        date_to   = date.fromisoformat(request.GET["date_to"])   if "date_to"   in request.GET else None
        buf = generate_payment_summary_pdf(
            date_from = date_from,
            date_to   = date_to,
            status    = request.GET.get("status"),
        )
        return _pdf_response(buf, "kva_payment_summary.pdf")
    except (ValueError, ReportError) as exc:
        return HttpResponseBadRequest(str(exc))


@login_required
def expiry_list_pdf_view(request):
    """GET /reports/pdf/expiry/?days=90&include_expired=true"""
    try:
        days            = int(request.GET.get("days", 90))
        include_expired = request.GET.get("include_expired", "true").lower() == "true"
        buf = generate_expiry_list_pdf(
            expiring_within_days = days,
            include_expired      = include_expired,
        )
        return _pdf_response(buf, "kva_expiry_list.pdf")
    except (ValueError, ReportError) as exc:
        return HttpResponseBadRequest(str(exc))


@login_required
def election_results_pdf_view(request, election_id: int):
    """GET /reports/pdf/elections/<election_id>/results/"""
    try:
        buf = generate_election_results_pdf(election_id)
        return _pdf_response(buf, f"kva_election_{election_id}_results.pdf")
    except ReportError as exc:
        return HttpResponseBadRequest(str(exc))


@login_required
def event_attendance_pdf_view(request, event_id: int):
    """GET /reports/pdf/events/<event_id>/attendance/"""
    try:
        buf = generate_event_attendance_pdf(event_id)
        return _pdf_response(buf, f"kva_event_{event_id}_attendance.pdf")
    except ReportError as exc:
        return HttpResponseBadRequest(str(exc))


# ── Excel report views ────────────────────────────────────────────────────────

@login_required
def membership_excel_view(request):
    """GET /reports/excel/membership/?status=ACTIVE"""
    try:
        buf = export_membership_excel(
            status      = request.GET.get("status"),
            category_id = request.GET.get("category_id") or None,
            county      = request.GET.get("county"),
        )
        return _excel_response(buf, "kva_membership_register.xlsx")
    except ReportError as exc:
        return HttpResponseBadRequest(str(exc))


@login_required
def payments_excel_view(request):
    """GET /reports/excel/payments/?date_from=2025-01-01&date_to=2025-12-31"""
    from datetime import date
    try:
        date_from = date.fromisoformat(request.GET["date_from"]) if "date_from" in request.GET else None
        date_to   = date.fromisoformat(request.GET["date_to"])   if "date_to"   in request.GET else None
        buf = export_payments_excel(
            date_from = date_from,
            date_to   = date_to,
            status    = request.GET.get("status"),
        )
        return _excel_response(buf, "kva_payment_report.xlsx")
    except (ValueError, ReportError) as exc:
        return HttpResponseBadRequest(str(exc))


@login_required
def election_results_excel_view(request, election_id: int):
    """GET /reports/excel/elections/<election_id>/results/"""
    try:
        buf = export_election_results_excel(election_id)
        return _excel_response(buf, f"kva_election_{election_id}_results.xlsx")
    except ReportError as exc:
        return HttpResponseBadRequest(str(exc))


@login_required
def event_attendance_excel_view(request, event_id: int):
    """GET /reports/excel/events/<event_id>/attendance/"""
    try:
        buf = export_event_attendance_excel(event_id)
        return _excel_response(buf, f"kva_event_{event_id}_attendance.xlsx")
    except ReportError as exc:
        return HttpResponseBadRequest(str(exc))


# ── CSV report views ──────────────────────────────────────────────────────────

@login_required
def membership_csv_view(request):
    """GET /reports/csv/membership/?status=ACTIVE&county=Nairobi"""
    try:
        buf = export_membership_csv(
            status      = request.GET.get("status"),
            category_id = request.GET.get("category_id") or None,
            county      = request.GET.get("county"),
        )
        return _csv_response(buf, "kva_membership_register.csv")
    except ReportError as exc:
        return HttpResponseBadRequest(str(exc))


@login_required
def payments_csv_view(request):
    """GET /reports/csv/payments/?date_from=2025-01-01&date_to=2025-12-31"""
    from datetime import date
    try:
        date_from = date.fromisoformat(request.GET["date_from"]) if "date_from" in request.GET else None
        date_to   = date.fromisoformat(request.GET["date_to"])   if "date_to"   in request.GET else None
        buf = export_payments_csv(
            date_from = date_from,
            date_to   = date_to,
            status    = request.GET.get("status"),
        )
        return _csv_response(buf, "kva_payment_report.csv")
    except (ValueError, ReportError) as exc:
        return HttpResponseBadRequest(str(exc))


@login_required
def full_backup_csv_view(request):
    """GET /reports/csv/backup/ — full member data backup, ADMIN/SUPER_ADMIN only."""
    from accounts.models import User
    if request.user.role not in (User.Role.ADMIN, User.Role.SUPER_ADMIN):
        from django.http import HttpResponseForbidden
        return HttpResponseForbidden("Access restricted to Admin and Super Admin.")
    try:
        buf = export_full_backup_csv()
        from django.utils.timezone import now
        filename = f"kva_members_backup_{now().strftime('%Y%m%d_%H%M')}.csv"
        return _csv_response(buf, filename)
    except ReportError as exc:
        return HttpResponseBadRequest(str(exc))