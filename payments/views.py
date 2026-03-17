# payments/views.py
# ─────────────────────────────────────────────────────────────────────────────
# M-Pesa STK Push payment flow.
#
# Flow
# ────
#   1. Member clicks "Pay Now" on an invoice
#      POST /payments/invoices/<id>/pay/  →  initiate_stk_push()
#        • Validates invoice ownership and balance
#        • Creates MpesaTransaction(status=INITIATED) before calling Daraja
#          so we have a DB record even if the network call fails
#        • Calls mpesa.stk_push() — all Daraja HTTP logic lives in mpesa.py
#        • Stores MerchantRequestID + CheckoutRequestID on the transaction
#        • Returns JSON {ok, transaction_id, checkout_request_id, message}
#
#   2. Daraja calls our callback asynchronously
#      POST /payments/mpesa/callback/  →  mpesa_callback()
#        • Always returns HTTP 200 — Daraja retries on 4xx/5xx
#        • Looks up MpesaTransaction by checkout_request_id
#        • Delegates to transaction.process_callback(data) (logic in model)
#          process_callback() updates status, calls invoice.apply_payment(),
#          and calls member.renew_membership() on success
#        • Creates a PaymentReceipt record on success
#
#   3. Frontend polls for result
#      GET /payments/status/<checkout_request_id>/  →  payment_status()
#        • Returns JSON with current status, receipt number, is_complete flag
#        • Frontend uses is_complete to stop polling and show result
#
# MpesaTransaction field names (all verified against models.py)
# ──────────────────────────────────────────────────────────────
#   invoice                → FK Invoice  (related_name="mpesa_transactions")
#   member                 → FK members.Member
#   phone_number           → CharField(max_length=15)
#   amount                 → DecimalField
#   account_reference      → CharField(max_length=50)
#   transaction_desc       → CharField(max_length=150)
#   merchant_request_id    → CharField(max_length=100)
#   checkout_request_id    → CharField(max_length=100, db_index=True)
#   result_code            → CharField(max_length=10, null=True)
#   result_desc            → TextField
#   mpesa_receipt_number   → CharField(max_length=50)
#   status                 → TransactionStatus choices
#   raw_response           → JSONField
# ─────────────────────────────────────────────────────────────────────────────

import json
import logging

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import Invoice, MpesaTransaction, PaymentReceipt
from .mpesa import MpesaError, normalise_phone, stk_push

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Helper
# ─────────────────────────────────────────────────────────────────────────────

def _try_parse_json_body(request) -> dict:
    """Safely parse a JSON request body; returns empty dict on failure."""
    try:
        return json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}


# ─────────────────────────────────────────────────────────────────────────────
# 1. Initiate STK Push
# ─────────────────────────────────────────────────────────────────────────────

@login_required
@require_POST
def initiate_stk_push(request, invoice_id: int):
    """
    POST /payments/invoices/<invoice_id>/pay/

    Kicks off an M-Pesa STK Push for the given invoice.
    The authenticated user must be the invoice's member.

    Request body (JSON or form-encoded):
        phone_number  — optional; falls back to the member's registered phone.

    Response JSON:
        {ok: true,  transaction_id, checkout_request_id, message}
        {ok: false, error}
    """
    invoice = get_object_or_404(Invoice, pk=invoice_id)

    # ── Ownership ────────────────────────────────────────────────────────────
    try:
        member = request.user.member_profile
    except Exception:
        return JsonResponse(
            {"ok": False, "error": "Member profile not found."},
            status=403,
        )

    if invoice.member != member:
        raise PermissionDenied("You can only pay your own invoices.")

    # ── Guard already-paid / zero-balance ────────────────────────────────────
    if invoice.status == Invoice.Status.PAID:
        return JsonResponse(
            {"ok": False, "error": "This invoice has already been paid."},
            status=400,
        )

    if invoice.balance_due <= 0:
        return JsonResponse(
            {"ok": False, "error": "No balance due on this invoice."},
            status=400,
        )

    # ── Resolve phone ────────────────────────────────────────────────────────
    raw_phone = (
        _try_parse_json_body(request).get("phone_number")
        or request.POST.get("phone_number")
        or getattr(request.user, "phone_number", None)
    )

    if not raw_phone:
        return JsonResponse(
            {"ok": False, "error": "No phone number provided. Please update your profile."},
            status=400,
        )

    try:
        phone = normalise_phone(raw_phone)
    except ValueError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)

    # ── Create DB record BEFORE calling Daraja ───────────────────────────────
    # Persisted first so there is always a row to update, even on network failure.
    txn = MpesaTransaction.objects.create(
        invoice           = invoice,
        member            = member,
        phone_number      = phone,
        amount            = invoice.balance_due,
        account_reference = invoice.invoice_number,
        transaction_desc  = "KVA Membership",
        status            = MpesaTransaction.TransactionStatus.INITIATED,
    )

    # ── Call Daraja ──────────────────────────────────────────────────────────
    try:
        daraja = stk_push(
            phone             = phone,
            amount            = int(invoice.balance_due),
            account_reference = invoice.invoice_number,
            transaction_desc  = "KVA Membership",
        )
    except (MpesaError, ValueError) as exc:
        txn.status      = MpesaTransaction.TransactionStatus.FAILED
        txn.result_desc = str(exc)
        txn.save(update_fields=["status", "result_desc"])
        logger.error("STK Push FAILED  invoice=%s  error=%s", invoice.invoice_number, exc)
        return JsonResponse({"ok": False, "error": str(exc)}, status=502)

    # ── Store Daraja IDs ─────────────────────────────────────────────────────
    txn.merchant_request_id = daraja.get("MerchantRequestID", "")
    txn.checkout_request_id = daraja.get("CheckoutRequestID", "")
    txn.save(update_fields=["merchant_request_id", "checkout_request_id"])

    logger.info(
        "STK Push INITIATED  invoice=%s  phone=%s  checkout_id=%s",
        invoice.invoice_number, phone, txn.checkout_request_id,
    )

    return JsonResponse({
        "ok":                  True,
        "transaction_id":      txn.pk,
        "checkout_request_id": txn.checkout_request_id,
        "message": (
            f"A payment prompt has been sent to {raw_phone}. "
            "Please enter your M-Pesa PIN to complete the payment."
        ),
    })


# ─────────────────────────────────────────────────────────────────────────────
# 2. Daraja Callback
# ─────────────────────────────────────────────────────────────────────────────

@csrf_exempt
@require_POST
def mpesa_callback(request):
    """
    POST /payments/mpesa/callback/

    Receives the async STK Push result from Safaricom Daraja.
    MUST always return HTTP 200 — any other code triggers Daraja retries.
    """
    # ── Parse ────────────────────────────────────────────────────────────────
    try:
        callback_data = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        logger.error("mpesa_callback: unparseable body")
        return HttpResponse("OK", status=200)

    # ── Extract CheckoutRequestID ─────────────────────────────────────────────
    try:
        checkout_id = (
            callback_data
            .get("Body", {})
            .get("stkCallback", {})
            .get("CheckoutRequestID", "")
        )
    except AttributeError:
        logger.error("mpesa_callback: unexpected payload shape: %s", callback_data)
        return HttpResponse("OK", status=200)

    if not checkout_id:
        logger.warning("mpesa_callback: no CheckoutRequestID in payload")
        return HttpResponse("OK", status=200)

    # ── Look up transaction ───────────────────────────────────────────────────
    try:
        txn = MpesaTransaction.objects.get(checkout_request_id=checkout_id)
    except MpesaTransaction.DoesNotExist:
        logger.warning("mpesa_callback: unknown checkout_request_id=%s", checkout_id)
        return HttpResponse("OK", status=200)

    # ── Delegate to model ─────────────────────────────────────────────────────
    try:
        success = txn.process_callback(callback_data)
        logger.info(
            "mpesa_callback  checkout_id=%s  success=%s  receipt=%s",
            checkout_id, success, txn.mpesa_receipt_number,
        )
        if success and txn.invoice:
            PaymentReceipt.objects.get_or_create(
                invoice  = txn.invoice,
                defaults = {"transaction": txn},
            )
    except Exception as exc:
        logger.exception(
            "mpesa_callback: processing error checkout_id=%s: %s",
            checkout_id, exc,
        )

    return HttpResponse("OK", status=200)


# ─────────────────────────────────────────────────────────────────────────────
# 3. Payment Status Poll
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def payment_status(request, checkout_request_id: str):
    """
    GET /payments/status/<checkout_request_id>/

    Frontend polls this every few seconds after initiating a payment.
    When is_complete is true, stop polling and show the result.

    The authenticated user must own the transaction.
    """
    txn = get_object_or_404(MpesaTransaction, checkout_request_id=checkout_request_id)

    try:
        member = request.user.member_profile
        if txn.member != member:
            raise PermissionDenied()
    except PermissionDenied:
        raise
    except Exception:
        raise PermissionDenied("Member profile not found.")

    terminal = {
        MpesaTransaction.TransactionStatus.SUCCESS,
        MpesaTransaction.TransactionStatus.FAILED,
        MpesaTransaction.TransactionStatus.CANCELLED,
        MpesaTransaction.TransactionStatus.TIMEOUT,
    }

    return JsonResponse({
        "status":               txn.status,
        "mpesa_receipt_number": txn.mpesa_receipt_number,
        "result_desc":          txn.result_desc or txn.get_status_display(),
        "invoice_status":       (
            txn.invoice.get_status_display() if txn.invoice else None
        ),
        "is_complete":          txn.status in terminal,
    })


# ─────────────────────────────────────────────────────────────────────────────
# 4. Invoice Detail Page
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def invoice_detail(request, invoice_id: int):
    """
    GET /payments/invoices/<invoice_id>/

    Renders the invoice page with the Pay Now button.
    The button calls initiate_stk_push() via AJAX (see invoice_detail.html).

    Context:
        invoice      — Invoice instance
        member       — Member instance
        transactions — MpesaTransaction QS for this invoice, newest first
    """
    invoice = get_object_or_404(Invoice, pk=invoice_id)

    try:
        member = request.user.member_profile
    except Exception:
        raise PermissionDenied("Member profile not found.")

    if invoice.member != member:
        raise PermissionDenied("You can only view your own invoices.")

    return render(request, "payments/invoice_detail.html", {
        "invoice":      invoice,
        "member":       member,
        # .mpesa_transactions is the related_name on MpesaTransaction.invoice FK
        "transactions": invoice.mpesa_transactions.order_by("-created_at"),
    })