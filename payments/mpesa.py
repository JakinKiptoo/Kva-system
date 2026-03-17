# payments/mpesa.py
# ─────────────────────────────────────────────────────────────────────────────
# Safaricom Daraja API helpers.
#
# Public API
# ──────────
#   generate_access_token()  → str
#       Fetch a short-lived OAuth2 token from Daraja.
#       Token lifetime = 3 600 s.  Cache it in production:
#           from django.core.cache import cache
#           token = cache.get("mpesa_token") or generate_access_token()
#           cache.set("mpesa_token", token, timeout=3500)
#
#   stk_push(phone, amount, account_reference, transaction_desc) → dict
#       Trigger an STK Push and return the raw Daraja response dict.
#       Raises MpesaError on any failure.
#
#   normalise_phone(raw) → str
#       Convert any Kenyan format to 2547XXXXXXXX.
#       Raises ValueError on unrecognisable input.
#
# All settings are read from django.conf.settings:
#   MPESA_ENVIRONMENT      "sandbox" | "production"
#   MPESA_CONSUMER_KEY
#   MPESA_CONSUMER_SECRET
#   MPESA_SHORTCODE
#   MPESA_PASSKEY
#   MPESA_CALLBACK_URL
#   MPESA_TRANSACTION_TYPE  e.g. "CustomerPayBillOnline"
# ─────────────────────────────────────────────────────────────────────────────

from __future__ import annotations

import base64
import logging
import re
from datetime import datetime

import requests
from django.conf import settings

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Exceptions
# ─────────────────────────────────────────────────────────────────────────────

class MpesaError(Exception):
    """
    Raised for any Daraja API error — network failures, bad credentials,
    rejected STK Push, or unexpected response shapes.
    Catch this in views; do not let it propagate to the user unchecked.
    """


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _base_url() -> str:
    """Return the correct Daraja base URL for the configured environment."""
    env = getattr(settings, "MPESA_ENVIRONMENT", "sandbox").lower()
    if env == "production":
        return "https://api.safaricom.co.ke"
    return "https://sandbox.safaricom.co.ke"


def _stk_password() -> tuple[str, str]:
    """
    Build the STK Push password and timestamp.

    password = base64( shortcode + passkey + timestamp )
    timestamp format: YYYYMMDDHHmmss

    Returns:
        (password_b64, timestamp_str)
    """
    shortcode = str(settings.MPESA_SHORTCODE)
    passkey   = str(settings.MPESA_PASSKEY)
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    raw       = shortcode + passkey + timestamp
    password  = base64.b64encode(raw.encode("utf-8")).decode("utf-8")
    return password, timestamp


# ─────────────────────────────────────────────────────────────────────────────
# Public: generate_access_token
# ─────────────────────────────────────────────────────────────────────────────

def generate_access_token() -> str:
    """
    Fetch a Daraja OAuth2 access token using client-credentials flow.

    Returns:
        The access_token string (valid for ~3600 s).

    Raises:
        MpesaError if Daraja is unreachable or returns an error.
    """
    consumer_key    = settings.MPESA_CONSUMER_KEY
    consumer_secret = settings.MPESA_CONSUMER_SECRET

    if not consumer_key or not consumer_secret:
        raise MpesaError(
            "MPESA_CONSUMER_KEY and MPESA_CONSUMER_SECRET must be set in settings."
        )

    url = f"{_base_url()}/oauth/v1/generate?grant_type=client_credentials"

    try:
        resp = requests.get(
            url,
            auth=(consumer_key, consumer_secret),
            timeout=15,
        )
        resp.raise_for_status()
    except requests.Timeout:
        raise MpesaError("Daraja token request timed out (15 s).")
    except requests.ConnectionError as exc:
        raise MpesaError(f"Cannot reach Daraja ({_base_url()}): {exc}") from exc
    except requests.HTTPError as exc:
        raise MpesaError(
            f"Daraja token request returned HTTP {resp.status_code}: {resp.text}"
        ) from exc

    token = resp.json().get("access_token")
    if not token:
        raise MpesaError(
            f"access_token missing from Daraja response: {resp.text}"
        )

    logger.debug("Daraja access token obtained (env=%s)", getattr(settings, "MPESA_ENVIRONMENT", "sandbox"))
    return token


# ─────────────────────────────────────────────────────────────────────────────
# Public: normalise_phone
# ─────────────────────────────────────────────────────────────────────────────

def normalise_phone(raw: str) -> str:
    """
    Normalise a Kenyan phone number to the format Daraja requires: 2547XXXXXXXX.

    Accepted inputs:
        0712345678      → 254712345678
        +254712345678   → 254712345678
        254712345678    → 254712345678  (already correct)
        712345678       → 254712345678  (9-digit local format)

    Raises:
        ValueError if the number cannot be confidently normalised.
    """
    phone = re.sub(r"[\s\-().]", "", str(raw)).strip()

    if phone.startswith("+"):
        phone = phone[1:]

    # 10-digit starting with 0  →  replace leading 0 with 254
    if re.match(r"^0\d{9}$", phone):
        phone = "254" + phone[1:]

    # 9-digit local (no country code, no leading zero)
    elif re.match(r"^[71]\d{8}$", phone):
        phone = "254" + phone

    # Should now be 12-digit starting with 254
    if not re.match(r"^254\d{9}$", phone):
        raise ValueError(
            f"Cannot normalise phone number '{raw}'. "
            "Expected Kenyan number in format 07XXXXXXXX, +2547XXXXXXXX, or 2547XXXXXXXX."
        )

    return phone


# ─────────────────────────────────────────────────────────────────────────────
# Public: stk_push
# ─────────────────────────────────────────────────────────────────────────────

def stk_push(
    phone:             str,
    amount:            int | float,
    account_reference: str,
    transaction_desc:  str = "KVA Payment",
) -> dict:
    """
    Trigger a Daraja STK Push (Lipa Na M-Pesa Online).

    Args:
        phone:             Recipient phone in any Kenyan format.
                           Normalised automatically via normalise_phone().
        amount:            KES amount (Daraja requires an integer; decimals
                           are truncated).
        account_reference: Shown on the member's handset (max 12 chars).
        transaction_desc:  Short description (max 13 chars on some handsets).

    Returns:
        The full Daraja JSON response as a dict.  Key fields:
            MerchantRequestID   — store on MpesaTransaction.merchant_request_id
            CheckoutRequestID   — store on MpesaTransaction.checkout_request_id
            ResponseCode        — "0" means accepted (NOT yet paid)
            ResponseDescription — human-readable Daraja message
            CustomerMessage     — message shown to customer

    Raises:
        MpesaError on network errors, HTTP errors, or ResponseCode != "0".
        ValueError  if phone cannot be normalised (from normalise_phone).
    """
    phone_normalised = normalise_phone(phone)
    token            = generate_access_token()
    password, timestamp = _stk_password()

    shortcode        = str(settings.MPESA_SHORTCODE)
    callback_url     = str(settings.MPESA_CALLBACK_URL)
    transaction_type = getattr(settings, "MPESA_TRANSACTION_TYPE", "CustomerPayBillOnline")

    payload = {
        "BusinessShortCode": shortcode,
        "Password":          password,
        "Timestamp":         timestamp,
        "TransactionType":   transaction_type,
        "Amount":            int(amount),          # Daraja rejects decimals
        "PartyA":            phone_normalised,
        "PartyB":            shortcode,
        "PhoneNumber":       phone_normalised,
        "CallBackURL":       callback_url,
        "AccountReference":  account_reference[:12],  # Daraja truncates silently
        "TransactionDesc":   transaction_desc[:13],   # visible on USSD prompt
    }

    url = f"{_base_url()}/mpesa/stkpush/v1/processrequest"

    try:
        resp = requests.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )
        resp.raise_for_status()
    except requests.Timeout:
        raise MpesaError("STK Push request timed out (30 s). Daraja may be slow.")
    except requests.ConnectionError as exc:
        raise MpesaError(f"Network error reaching Daraja: {exc}") from exc
    except requests.HTTPError as exc:
        raise MpesaError(
            f"Daraja STK Push returned HTTP {resp.status_code}: {resp.text}"
        ) from exc

    data = resp.json()

    if data.get("ResponseCode") != "0":
        raise MpesaError(
            f"Daraja rejected the STK Push: "
            f"{data.get('ResponseDescription', 'No description')} "
            f"(ResponseCode={data.get('ResponseCode')})"
        )

    logger.info(
        "STK Push accepted — CheckoutRequestID=%s phone=%s amount=%s",
        data.get("CheckoutRequestID"), phone_normalised, int(amount),
    )
    return data