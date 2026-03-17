# reports/services.py
# ─────────────────────────────────────────────────────────────────────────────
# Service layer for PDF (WeasyPrint) and Excel (openpyxl) report generation.
#
# Each public function follows the same contract:
#   - Accepts filter kwargs (date range, category, status, etc.)
#   - Returns a BytesIO buffer ready to be streamed in an HttpResponse
#   - Raises ReportError on unrecoverable failures
#
# Usage in a view:
#   buf = generate_membership_pdf(status="ACTIVE")
#   return HttpResponse(buf.getvalue(), content_type="application/pdf",
#       headers={"Content-Disposition": 'attachment; filename="membership.pdf"'})
#
# Dependencies (add to requirements.txt):
#   weasyprint>=60.0
#   openpyxl>=3.1.0
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import io
import logging
from datetime import date, datetime
from typing import Optional

logger = logging.getLogger(__name__)


class ReportError(Exception):
    """Raised when a report cannot be generated."""


# ═════════════════════════════════════════════════════════════════════════════
# SECTION A — PDF Reports (WeasyPrint)
# ═════════════════════════════════════════════════════════════════════════════

def _render_pdf(html_string: str) -> io.BytesIO:
    """
    Internal helper: convert an HTML string to a PDF BytesIO buffer.

    Tries WeasyPrint first (best output quality).
    Falls back to xhtml2pdf if WeasyPrint's system libraries (GTK/Pango)
    are not available — xhtml2pdf is pure-Python and works on Windows
    without any extra system packages.

    Install options:
        pip install weasyprint          # requires GTK runtime on Windows
        pip install xhtml2pdf           # pure Python, no system deps
    """
    # ── Try WeasyPrint ────────────────────────────────────────────────────────
    try:
        from weasyprint import HTML
        buf = io.BytesIO()
        HTML(string=html_string).write_pdf(buf)
        buf.seek(0)
        return buf
    except Exception as wp_exc:
        # WeasyPrint failed (missing system libs on Windows, or not installed)
        logger.warning("WeasyPrint unavailable (%s), falling back to xhtml2pdf.", wp_exc)

    # ── Fallback: xhtml2pdf ───────────────────────────────────────────────────
    try:
        from xhtml2pdf import pisa
    except ImportError as exc:
        raise ReportError(
            "No PDF library available. Install either:\n"
            "  pip install xhtml2pdf        (pure Python, works on Windows)\n"
            "  pip install weasyprint       (better quality, needs GTK on Windows)"
        ) from exc

    buf = io.BytesIO()
    result = pisa.CreatePDF(html_string, dest=buf)
    if result.err:
        raise ReportError(f"xhtml2pdf conversion failed with {result.err} error(s).")
    buf.seek(0)
    return buf


def _get_template_html(template_name: str, context: dict) -> str:
    """Render a Django template to an HTML string for WeasyPrint."""
    from django.template.loader import render_to_string
    return render_to_string(template_name, context)


# ─────────────────────────────────────────────────────────────────────────────
# A1. Membership Register PDF
# ─────────────────────────────────────────────────────────────────────────────

def generate_membership_pdf(
    status: Optional[str] = None,
    category_id: Optional[int] = None,
    county: Optional[str] = None,
    as_of: Optional[date] = None,
) -> io.BytesIO:
    """
    Generate a PDF membership register.

    Args:
        status:      Filter by Member.Status value e.g. "ACTIVE", "EXPIRED".
                     Pass None to include all statuses.
        category_id: Filter by MemberCategory.pk.
        county:      Filter by county name (case-insensitive contains).
        as_of:       Report date shown in the header. Defaults to today.

    Returns:
        BytesIO containing the PDF bytes.
    """
    from members.models import Member

    qs = Member.objects.select_related(
        "user", "category", "subcategory"
    ).order_by("membership_number")

    if status:
        qs = qs.filter(status=status)
    if category_id:
        qs = qs.filter(category_id=category_id)
    if county:
        qs = qs.filter(county__icontains=county)

    context = {
        "members":   qs,
        "as_of":     as_of or date.today(),
        "status":    status or "All",
        "total":     qs.count(),
        "generated": datetime.now(),
    }

    try:
        html = _get_template_html("reports/membership_register.html", context)
        logger.info("generate_membership_pdf: %d members, status=%s", qs.count(), status)
        return _render_pdf(html)
    except Exception as exc:
        logger.exception("generate_membership_pdf failed")
        raise ReportError(f"Could not generate membership PDF: {exc}") from exc


# ─────────────────────────────────────────────────────────────────────────────
# A2. Payment Summary PDF
# ─────────────────────────────────────────────────────────────────────────────

def generate_payment_summary_pdf(
    date_from: Optional[date] = None,
    date_to:   Optional[date] = None,
    status:    Optional[str]  = None,
) -> io.BytesIO:
    """
    Generate a PDF summary of invoices and M-Pesa transactions.

    Args:
        date_from: Start of date range (inclusive). Defaults to first day of current month.
        date_to:   End of date range (inclusive).   Defaults to today.
        status:    Invoice status filter e.g. "PAID", "PENDING", "OVERDUE".
    """
    from payments.models import Invoice
    from django.db.models import Sum

    today      = date.today()
    date_from  = date_from or today.replace(day=1)
    date_to    = date_to   or today

    qs = Invoice.objects.filter(
        created_at__date__gte=date_from,
        created_at__date__lte=date_to,
    ).select_related("member__user", "member__category")

    if status:
        qs = qs.filter(status=status)

    totals = qs.aggregate(
        total_invoiced=Sum("amount"),
        total_paid=Sum("amount_paid"),
    )

    context = {
        "invoices":        qs.order_by("-created_at"),
        "date_from":       date_from,
        "date_to":         date_to,
        "status_filter":   status or "All",
        "total_invoiced":  totals["total_invoiced"] or 0,
        "total_paid":      totals["total_paid"]     or 0,
        "total_balance":   (totals["total_invoiced"] or 0) - (totals["total_paid"] or 0),
        "generated":       datetime.now(),
    }

    try:
        html = _get_template_html("reports/payment_summary.html", context)
        logger.info("generate_payment_summary_pdf: %d invoices", qs.count())
        return _render_pdf(html)
    except Exception as exc:
        logger.exception("generate_payment_summary_pdf failed")
        raise ReportError(f"Could not generate payment summary PDF: {exc}") from exc


# ─────────────────────────────────────────────────────────────────────────────
# A3. Expiry List PDF
# ─────────────────────────────────────────────────────────────────────────────

def generate_expiry_list_pdf(
    expiring_within_days: int = 90,
    include_expired: bool = True,
) -> io.BytesIO:
    """
    Generate a PDF of members whose membership is expiring soon or already expired.

    Args:
        expiring_within_days: Include members expiring within this many days.
        include_expired:       Include members already past their expiry date.
    """
    from members.models import Member
    from datetime import timedelta

    today    = date.today()
    cutoff   = today + timedelta(days=expiring_within_days)

    qs = Member.objects.filter(
        membership_expiry__lte=cutoff
    ).select_related("user", "category").order_by("membership_expiry")

    if not include_expired:
        qs = qs.filter(membership_expiry__gte=today)

    context = {
        "members":              qs,
        "today":                today,
        "cutoff":               cutoff,
        "expiring_within_days": expiring_within_days,
        "include_expired":      include_expired,
        "total":                qs.count(),
        "generated":            datetime.now(),
    }

    try:
        html = _get_template_html("reports/expiry_list.html", context)
        logger.info("generate_expiry_list_pdf: %d members", qs.count())
        return _render_pdf(html)
    except Exception as exc:
        logger.exception("generate_expiry_list_pdf failed")
        raise ReportError(f"Could not generate expiry list PDF: {exc}") from exc


# ─────────────────────────────────────────────────────────────────────────────
# A4. Election Results PDF
# ─────────────────────────────────────────────────────────────────────────────

def generate_election_results_pdf(election_id: int) -> io.BytesIO:
    """
    Generate a PDF of results for a given election.
    Only callable after election status is RESULTS or CLOSED.

    Args:
        election_id: PK of the voting.Election to report on.
    """
    from voting.models import Election, ElectionPosition, Candidate

    try:
        election = Election.objects.get(pk=election_id)
    except Election.DoesNotExist as exc:
        raise ReportError(f"Election {election_id} not found.") from exc

    positions = (
        ElectionPosition.objects
        .filter(election=election)
        .prefetch_related(
            "candidates__member__user",
            "candidates__votes",
        )
        .order_by("order", "title")
    )

    # Build result rows per position.
    # Candidate.vote_count is a @property that counts self.votes — no custom
    # manager method needed. We load approved candidates and sort in Python
    # so the property is evaluated after prefetch_related has already cached
    # the related votes, meaning no extra queries per candidate.
    results = []
    for pos in positions:
        approved = list(pos.candidates.filter(status="APPROVED"))
        approved_sorted = sorted(approved, key=lambda c: c.vote_count, reverse=True)
        results.append({
            "position":    pos,
            "candidates":  approved_sorted,
            "total_votes": sum(c.vote_count for c in approved_sorted),
        })

    context = {
        "election":    election,
        "results":     results,
        "total_cast":  election.total_votes_cast(),
        "generated":   datetime.now(),
    }

    try:
        html = _get_template_html("reports/election_results.html", context)
        logger.info("generate_election_results_pdf: election=%d", election_id)
        return _render_pdf(html)
    except Exception as exc:
        logger.exception("generate_election_results_pdf failed")
        raise ReportError(f"Could not generate election results PDF: {exc}") from exc


# ─────────────────────────────────────────────────────────────────────────────
# A5. Event Attendance PDF
# ─────────────────────────────────────────────────────────────────────────────

def generate_event_attendance_pdf(event_id: int) -> io.BytesIO:
    """
    Generate a PDF attendance sheet for a given event.

    Args:
        event_id: PK of the events.Event to report on.
    """
    from events.models import Event, Attendance

    try:
        event = Event.objects.get(pk=event_id)
    except Event.DoesNotExist as exc:
        raise ReportError(f"Event {event_id} not found.") from exc

    attendances = (
        Attendance.objects
        .filter(event=event)
        .select_related("member__user", "member__category")
        .order_by("checked_in_at")
    )

    context = {
        "event":       event,
        "attendances": attendances,
        "total":       attendances.count(),
        "generated":   datetime.now(),
    }

    try:
        html = _get_template_html("reports/event_attendance.html", context)
        logger.info("generate_event_attendance_pdf: event=%d, %d attendees", event_id, attendances.count())
        return _render_pdf(html)
    except Exception as exc:
        logger.exception("generate_event_attendance_pdf failed")
        raise ReportError(f"Could not generate attendance PDF: {exc}") from exc


# ═════════════════════════════════════════════════════════════════════════════
# SECTION B — Excel Reports (openpyxl)
# ═════════════════════════════════════════════════════════════════════════════

def _make_workbook():
    """Create a styled openpyxl workbook with KVA house styles."""
    try:
        import openpyxl
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    except ImportError as exc:
        raise ReportError(
            "openpyxl is not installed. Run: pip install openpyxl"
        ) from exc

    wb = openpyxl.Workbook()
    return wb


def _style_header_row(ws, row: int, col_count: int):
    """Apply KVA green header styling to a given row in a worksheet."""
    try:
        from openpyxl.styles import Font, PatternFill, Alignment
    except ImportError:
        return  # already guarded by _make_workbook

    KVA_GREEN = "1F6B35"   # KVA brand green — adjust hex if needed
    HEADER_FONT_COLOR = "FFFFFF"

    for col in range(1, col_count + 1):
        cell = ws.cell(row=row, column=col)
        cell.font      = Font(bold=True, color=HEADER_FONT_COLOR, size=11)
        cell.fill      = PatternFill("solid", fgColor=KVA_GREEN)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


# ─────────────────────────────────────────────────────────────────────────────
# B1. Membership Export Excel
# ─────────────────────────────────────────────────────────────────────────────

def export_membership_excel(
    status:      Optional[str] = None,
    category_id: Optional[int] = None,
    county:      Optional[str] = None,
) -> io.BytesIO:
    """
    Export a full membership register to Excel.

    Args:
        status:      Member.Status filter. None = all statuses.
        category_id: Filter by MemberCategory.pk.
        county:      Filter by county (case-insensitive contains).

    Returns:
        BytesIO containing the .xlsx file bytes.
    """
    from members.models import Member

    qs = Member.objects.select_related(
        "user", "category", "subcategory"
    ).order_by("membership_number")

    if status:
        qs = qs.filter(status=status)
    if category_id:
        qs = qs.filter(category_id=category_id)
    if county:
        qs = qs.filter(county__icontains=county)

    wb = _make_workbook()
    ws = wb.active
    ws.title = "Membership Register"

    # ── Header row ────────────────────────────────────────────────────────────
    headers = [
        "No.", "Membership No.", "Full Name", "Email", "Phone",
        "Category", "Sub-Category", "Gender", "County",
        "Status", "Date Joined", "Expiry Date", "Days Until Expiry",
        "Employer", "Qualification",
    ]
    ws.append(headers)
    _style_header_row(ws, row=1, col_count=len(headers))

    # ── Data rows ─────────────────────────────────────────────────────────────
    for i, m in enumerate(qs, start=1):
        ws.append([
            i,
            m.membership_number,
            m.user.get_full_name(),
            m.user.email,
            m.user.phone_number,
            m.category.name,
            m.subcategory.name if m.subcategory else "",
            m.get_gender_display(),
            m.county,
            m.get_status_display(),
            m.date_joined,
            m.membership_expiry,
            m.days_until_expiry,
            m.employer,
            m.qualification,
        ])

    # ── Column widths ─────────────────────────────────────────────────────────
    col_widths = [5, 16, 28, 32, 16, 20, 20, 10, 18, 12, 14, 14, 18, 25, 25]
    for col_idx, width in enumerate(col_widths, start=1):
        ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = width

    # ── Summary row ───────────────────────────────────────────────────────────
    ws.append([])  # blank spacer
    ws.append(["", "Total Members:", qs.count()])
    ws.append(["", "Generated:", datetime.now().strftime("%Y-%m-%d %H:%M")])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    logger.info("export_membership_excel: %d rows exported", qs.count())
    return buf


# ─────────────────────────────────────────────────────────────────────────────
# B2. Payments Export Excel
# ─────────────────────────────────────────────────────────────────────────────

def export_payments_excel(
    date_from: Optional[date] = None,
    date_to:   Optional[date] = None,
    status:    Optional[str]  = None,
) -> io.BytesIO:
    """
    Export invoice and M-Pesa transaction data to Excel with two sheets:
      Sheet 1 — Invoices summary
      Sheet 2 — M-Pesa transaction log

    Args:
        date_from: Start of date range. Defaults to first day of current month.
        date_to:   End of date range.   Defaults to today.
        status:    Invoice status filter.
    """
    from payments.models import Invoice, MpesaTransaction
    from django.db.models import Sum

    today     = date.today()
    date_from = date_from or today.replace(day=1)
    date_to   = date_to   or today

    invoice_qs = Invoice.objects.filter(
        created_at__date__gte=date_from,
        created_at__date__lte=date_to,
    ).select_related("member__user", "member__category").order_by("-created_at")

    if status:
        invoice_qs = invoice_qs.filter(status=status)

    mpesa_qs = MpesaTransaction.objects.filter(
        created_at__date__gte=date_from,
        created_at__date__lte=date_to,
    ).select_related("member__user").order_by("-created_at")

    wb = _make_workbook()

    # ── Sheet 1: Invoices ─────────────────────────────────────────────────────
    ws1 = wb.active
    ws1.title = "Invoices"

    inv_headers = [
        "No.", "Invoice No.", "Member No.", "Member Name",
        "Category", "Type", "Amount (KES)", "Paid (KES)",
        "Balance (KES)", "Status", "Due Date", "Created",
    ]
    ws1.append(inv_headers)
    _style_header_row(ws1, row=1, col_count=len(inv_headers))

    for i, inv in enumerate(invoice_qs, start=1):
        ws1.append([
            i,
            inv.invoice_number,
            inv.member.membership_number,
            inv.member.user.get_full_name(),
            inv.member.category.name,
            inv.get_invoice_type_display(),
            float(inv.amount),
            float(inv.amount_paid),
            float(inv.balance_due),
            inv.get_status_display(),
            inv.due_date,
            inv.created_at.strftime("%Y-%m-%d %H:%M"),
        ])

    # Totals
    totals = invoice_qs.aggregate(Sum("amount"), Sum("amount_paid"))
    ws1.append([])
    ws1.append(["", "", "", "", "", "TOTALS:",
                float(totals["amount__sum"] or 0),
                float(totals["amount_paid__sum"] or 0),
                float((totals["amount__sum"] or 0) - (totals["amount_paid__sum"] or 0))])

    inv_widths = [5, 18, 16, 28, 20, 18, 15, 15, 15, 12, 14, 18]
    for col_idx, width in enumerate(inv_widths, start=1):
        ws1.column_dimensions[ws1.cell(row=1, column=col_idx).column_letter].width = width

    # ── Sheet 2: M-Pesa Transactions ─────────────────────────────────────────
    ws2 = wb.create_sheet(title="M-Pesa Transactions")

    mpesa_headers = [
        "No.", "Checkout Request ID", "Member No.", "Member Name",
        "Phone", "Amount (KES)", "Status", "Receipt No.",
        "Transaction Date", "Result Code", "Created",
    ]
    ws2.append(mpesa_headers)
    _style_header_row(ws2, row=1, col_count=len(mpesa_headers))

    for i, tx in enumerate(mpesa_qs, start=1):
        member_no   = tx.member.membership_number if tx.member else ""
        member_name = tx.member.user.get_full_name() if tx.member else ""
        ws2.append([
            i,
            tx.checkout_request_id,
            member_no,
            member_name,
            tx.phone_number,
            float(tx.amount),
            tx.get_status_display(),
            tx.mpesa_receipt_number,
            tx.transaction_date,
            tx.result_code,
            tx.created_at.strftime("%Y-%m-%d %H:%M"),
        ])

    mpesa_widths = [5, 36, 16, 28, 16, 15, 12, 20, 18, 12, 18]
    for col_idx, width in enumerate(mpesa_widths, start=1):
        ws2.column_dimensions[ws2.cell(row=1, column=col_idx).column_letter].width = width

    # ── Sheet 3: Summary ──────────────────────────────────────────────────────
    ws3 = wb.create_sheet(title="Summary")
    ws3.append(["Kenya Veterinary Association — Financial Report"])
    ws3.append([f"Period: {date_from} to {date_to}"])
    ws3.append([f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}"])
    ws3.append([])
    ws3.append(["Metric", "Value"])
    _style_header_row(ws3, row=5, col_count=2)
    ws3.append(["Total Invoices",          invoice_qs.count()])
    ws3.append(["Total Invoiced (KES)",    float(totals["amount__sum"] or 0)])
    ws3.append(["Total Paid (KES)",        float(totals["amount_paid__sum"] or 0)])
    ws3.append(["Total Outstanding (KES)", float((totals["amount__sum"] or 0) - (totals["amount_paid__sum"] or 0))])
    ws3.append(["M-Pesa Transactions",     mpesa_qs.count()])
    ws3.append(["Successful Transactions", mpesa_qs.filter(status="SUCCESS").count()])
    ws3.column_dimensions["A"].width = 28
    ws3.column_dimensions["B"].width = 20

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    logger.info(
        "export_payments_excel: %d invoices, %d mpesa rows",
        invoice_qs.count(), mpesa_qs.count()
    )
    return buf


# ─────────────────────────────────────────────────────────────────────────────
# B3. Election Results Excel
# ─────────────────────────────────────────────────────────────────────────────

def export_election_results_excel(election_id: int) -> io.BytesIO:
    """
    Export election results to Excel.

    Args:
        election_id: PK of the voting.Election.
    """
    from voting.models import Election, ElectionPosition

    try:
        election = Election.objects.get(pk=election_id)
    except Election.DoesNotExist as exc:
        raise ReportError(f"Election {election_id} not found.") from exc

    positions = (
        ElectionPosition.objects
        .filter(election=election)
        .prefetch_related("candidates__member__user", "candidates__votes")
        .order_by("order", "title")
    )

    wb  = _make_workbook()
    ws  = wb.active
    ws.title = "Results"

    # Title block
    ws.append([f"ELECTION RESULTS: {election.title}"])
    ws.append([f"Voting period: {election.voting_start:%d %b %Y} – {election.voting_end:%d %b %Y}"])
    ws.append([f"Total votes cast: {election.total_votes_cast()}"])
    ws.append([f"Generated: {datetime.now():%Y-%m-%d %H:%M}"])
    ws.append([])

    row_cursor = 6
    for pos in positions:
        # Position header
        ws.append([pos.title.upper()])
        _style_header_row(ws, row=row_cursor, col_count=5)
        row_cursor += 1

        col_headers = ["Rank", "Candidate Name", "Membership No.", "Votes", "% of Total"]
        ws.append(col_headers)
        _style_header_row(ws, row=row_cursor, col_count=len(col_headers))
        row_cursor += 1

        approved = [c for c in pos.candidates.all() if c.status == "APPROVED"]
        approved_sorted = sorted(approved, key=lambda c: c.vote_count, reverse=True)
        pos_total = sum(c.vote_count for c in approved_sorted)

        for rank, cand in enumerate(approved_sorted, start=1):
            pct = round((cand.vote_count / pos_total * 100), 1) if pos_total else 0
            ws.append([
                rank,
                cand.member.user.get_full_name(),
                cand.member.membership_number,
                cand.vote_count,
                f"{pct}%",
            ])
            row_cursor += 1

        ws.append([])   # spacer between positions
        row_cursor += 1

    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 30
    ws.column_dimensions["C"].width = 18
    ws.column_dimensions["D"].width = 10
    ws.column_dimensions["E"].width = 12

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    logger.info("export_election_results_excel: election=%d", election_id)
    return buf


# ─────────────────────────────────────────────────────────────────────────────
# B4. Event Attendance Excel
# ─────────────────────────────────────────────────────────────────────────────

def export_event_attendance_excel(event_id: int) -> io.BytesIO:
    """
    Export attendance records for an event to Excel.

    Args:
        event_id: PK of the events.Event.
    """
    from events.models import Event, Attendance

    try:
        event = Event.objects.get(pk=event_id)
    except Event.DoesNotExist as exc:
        raise ReportError(f"Event {event_id} not found.") from exc

    attendances = (
        Attendance.objects
        .filter(event=event)
        .select_related("member__user", "member__category")
        .order_by("checked_in_at")
    )

    wb = _make_workbook()
    ws = wb.active
    ws.title = "Attendance"

    ws.append([f"EVENT ATTENDANCE: {event.title}"])
    ws.append([f"Date: {event.start_datetime:%d %b %Y}"])
    ws.append([f"Venue: {event.venue or 'N/A'}"])
    ws.append([f"Total Attendees: {attendances.count()}"])
    ws.append([])

    headers = [
        "No.", "Membership No.", "Full Name", "Email", "Phone",
        "Category", "Check-in Time", "Check-out Time",
        "Duration (min)", "Method",
    ]
    ws.append(headers)
    _style_header_row(ws, row=6, col_count=len(headers))

    for i, att in enumerate(attendances, start=1):
        ws.append([
            i,
            att.member.membership_number,
            att.member.user.get_full_name(),
            att.member.user.email,
            att.member.user.phone_number,
            att.member.category.name,
            att.checked_in_at.strftime("%H:%M"),
            att.checked_out_at.strftime("%H:%M") if att.checked_out_at else "",
            att.duration_minutes or "",
            att.get_check_in_method_display(),
        ])

    col_widths = [5, 16, 28, 30, 15, 20, 14, 14, 16, 14]
    for col_idx, width in enumerate(col_widths, start=1):
        ws.column_dimensions[ws.cell(row=6, column=col_idx).column_letter].width = width

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    logger.info("export_event_attendance_excel: event=%d, %d rows", event_id, attendances.count())
    return buf


# =============================================================================
# SECTION C — CSV Exports
# =============================================================================

def _csv_response_buffer(headers: list, rows) -> io.StringIO:
    """
    Internal helper: write headers + rows into a StringIO CSV buffer.
    rows: iterable of lists/tuples.
    """
    import csv
    buf = io.StringIO()
    writer = csv.writer(buf, quoting=csv.QUOTE_ALL)
    writer.writerow(headers)
    writer.writerows(rows)
    buf.seek(0)
    return buf


def export_membership_csv(
    status:      Optional[str] = None,
    category_id: Optional[int] = None,
    county:      Optional[str] = None,
) -> io.StringIO:
    """
    Export membership register as CSV.
    Returns a StringIO buffer (text mode — use HttpResponse with content_type text/csv).
    """
    from members.models import Member

    qs = (
        Member.objects
        .select_related("user", "category", "subcategory")
        .order_by("membership_number")
    )
    if status:
        qs = qs.filter(status=status)
    if category_id:
        qs = qs.filter(category_id=category_id)
    if county:
        qs = qs.filter(county__icontains=county)

    headers = [
        "Membership No.", "Full Name", "Email", "Phone",
        "Category", "Sub-Category", "Gender", "County",
        "National ID", "KRA PIN", "Employer", "Qualification",
        "Status", "Date Joined", "Expiry Date", "Days Until Expiry",
    ]

    rows = []
    for m in qs:
        rows.append([
            m.membership_number,
            m.user.get_full_name(),
            m.user.email,
            m.user.phone_number,
            m.category.name,
            m.subcategory.name if m.subcategory else "",
            m.get_gender_display(),
            m.county,
            m.national_id,
            m.kra_pin,
            m.employer,
            m.qualification,
            m.get_status_display(),
            m.date_joined,
            m.membership_expiry or "",
            m.days_until_expiry if m.days_until_expiry is not None else "",
        ])

    logger.info("export_membership_csv: %d rows", len(rows))
    return _csv_response_buffer(headers, rows)


def export_payments_csv(
    date_from: Optional[date] = None,
    date_to:   Optional[date] = None,
    status:    Optional[str]  = None,
) -> io.StringIO:
    """
    Export invoice payment data as CSV (single flat sheet).
    """
    from payments.models import Invoice

    today     = date.today()
    date_from = date_from or today.replace(day=1)
    date_to   = date_to   or today

    qs = (
        Invoice.objects
        .filter(
            created_at__date__gte=date_from,
            created_at__date__lte=date_to,
        )
        .select_related("member__user", "member__category")
        .order_by("-created_at")
    )
    if status:
        qs = qs.filter(status=status)

    headers = [
        "Invoice No.", "Member No.", "Member Name", "Category",
        "Type", "Amount (KES)", "Paid (KES)", "Balance (KES)",
        "Status", "Due Date", "Created At",
    ]

    rows = [
        [
            inv.invoice_number,
            inv.member.membership_number,
            inv.member.user.get_full_name(),
            inv.member.category.name,
            inv.get_invoice_type_display(),
            str(inv.amount),
            str(inv.amount_paid),
            str(inv.balance_due),
            inv.get_status_display(),
            inv.due_date,
            inv.created_at.strftime("%Y-%m-%d %H:%M"),
        ]
        for inv in qs
    ]

    logger.info("export_payments_csv: %d rows", len(rows))
    return _csv_response_buffer(headers, rows)


def export_full_backup_csv() -> io.StringIO:
    """
    Full member data backup CSV — all fields, all statuses.
    Intended for secretariat data backup / migration use.
    """
    from members.models import Member

    qs = (
        Member.objects
        .select_related("user", "category", "subcategory")
        .order_by("membership_number")
    )

    headers = [
        "membership_number", "first_name", "last_name", "email", "phone",
        "role", "category", "subcategory",
        "gender", "date_of_birth", "national_id", "kra_pin",
        "address", "county", "employer", "qualification",
        "status", "date_joined", "membership_expiry",
        "created_at", "updated_at",
    ]

    rows = [
        [
            m.membership_number,
            m.user.first_name,
            m.user.last_name,
            m.user.email,
            m.user.phone_number,
            m.user.role,
            m.category.name,
            m.subcategory.name if m.subcategory else "",
            m.gender,
            m.date_of_birth or "",
            m.national_id,
            m.kra_pin,
            m.address,
            m.county,
            m.employer,
            m.qualification,
            m.status,
            m.date_joined,
            m.membership_expiry or "",
            m.created_at.strftime("%Y-%m-%d %H:%M"),
            m.updated_at.strftime("%Y-%m-%d %H:%M"),
        ]
        for m in qs
    ]

    logger.info("export_full_backup_csv: %d rows", len(rows))
    return _csv_response_buffer(headers, rows)