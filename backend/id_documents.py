"""
Safe Scheme-Specific ID Document Handling (PAN, Aadhaar) & DEMO OTP helpers.

Rules enforced:
- Never store a full Aadhaar number anywhere (keep only last 4 digits: XXXX XXXX 1234).
- Store PAN only encrypted with Fernet (key from .env/config) and display masked (ABCDE****F).
- Never store plaintext OTPs; store only a salted PBKDF2 hash with 5-minute expiry and max 3 attempts.
- Never call external UIDAI/NSDL/DigiLocker APIs and never claim IDs are "verified" — use "Format check passed".
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from typing import Any

from cryptography.fernet import Fernet

try:
    from backend.doc_predictor import DOC_LABELS, fuzzy_name_similarity
    from backend.office_guidance import get_office_for_issue
except ImportError:
    from doc_predictor import DOC_LABELS, fuzzy_name_similarity  # type: ignore
    from office_guidance import get_office_for_issue  # type: ignore


PAN_REGEX = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
ID_CONSENT_LINE = "We use this only to prepare your application. Aadhaar is never stored in full."
UNVERIFIED_DOCS_MESSAGE = "Required documents not yet verified"
DEMO_OTP_BANNER = "DEMO ONLY: this OTP is simulated and no real verification happens"
NORMAL_MODE_OTP_MESSAGE = "Identity verification is not available in this version."

OTP_EXPIRY_MINUTES = 5
OTP_MAX_ATTEMPTS = 3

# Verhoeff multiplication, permutation, and inverse tables
_VERHOEFF_D = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 2, 3, 4, 0, 6, 7, 8, 9, 5),
    (2, 3, 4, 0, 1, 7, 8, 9, 5, 6),
    (3, 4, 0, 1, 2, 8, 9, 5, 6, 7),
    (4, 0, 1, 2, 3, 9, 5, 6, 7, 8),
    (5, 9, 8, 7, 6, 0, 4, 3, 2, 1),
    (6, 5, 9, 8, 7, 1, 0, 4, 3, 2),
    (7, 6, 5, 9, 8, 2, 1, 0, 4, 3),
    (8, 7, 6, 5, 9, 3, 2, 1, 0, 4),
    (9, 8, 7, 6, 5, 4, 3, 2, 1, 0),
)

_VERHOEFF_P = (
    (0, 1, 2, 3, 4, 5, 6, 7, 8, 9),
    (1, 5, 7, 6, 2, 8, 3, 0, 9, 4),
    (5, 8, 0, 3, 7, 9, 6, 1, 4, 2),
    (8, 9, 1, 6, 0, 4, 3, 5, 2, 7),
    (9, 4, 5, 3, 1, 2, 6, 8, 7, 0),
    (4, 2, 8, 6, 5, 7, 3, 9, 0, 1),
    (2, 7, 9, 3, 8, 0, 6, 4, 1, 5),
    (7, 0, 4, 6, 9, 1, 3, 2, 5, 8),
)


def verhoeff_validate(number_str: str) -> bool:
    """Return True if `number_str` passes the Verhoeff checksum."""
    if not number_str or not number_str.isdigit():
        return False
    c = 0
    for i, ch in enumerate(reversed(number_str)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[i % 8][int(ch)]]
    return c == 0


def verhoeff_checksum_digit(partial_digits: str) -> str:
    """Compute the Verhoeff check digit for a partial numeric string (useful in tests)."""
    inv = (0, 4, 3, 2, 1, 5, 6, 7, 8, 9)
    c = 0
    for i, ch in enumerate(reversed(partial_digits)):
        c = _VERHOEFF_D[c][_VERHOEFF_P[(i + 1) % 8][int(ch)]]
    return str(inv[c])


def get_scheme_id_requirements(scheme: dict[str, Any] | None) -> dict[str, Any]:
    """
    Determine whether PAN and/or Aadhaar should be collected for a scheme.
    If required_documents/required_docs is empty or unverified, return
    'Required documents not yet verified' and do NOT ask for PAN or Aadhaar.
    """
    if not scheme:
        return {
            "verified": False,
            "needs_pan": False,
            "needs_aadhaar": False,
            "message": UNVERIFIED_DOCS_MESSAGE,
            "consent_line": "",
        }

    req_docs_raw = scheme.get("required_documents")
    if req_docs_raw is None:
        req_docs_raw = scheme.get("required_docs")
    req_docs = [str(d).strip().lower() for d in (req_docs_raw or []) if str(d).strip()]

    if not req_docs or scheme.get("docs_verified") is False:
        return {
            "verified": False,
            "needs_pan": False,
            "needs_aadhaar": False,
            "message": UNVERIFIED_DOCS_MESSAGE,
            "consent_line": "",
        }

    needs_pan = "pan" in req_docs
    needs_aadhaar = "aadhaar" in req_docs
    return {
        "verified": True,
        "needs_pan": needs_pan,
        "needs_aadhaar": needs_aadhaar,
        "message": "",
        "consent_line": ID_CONSENT_LINE if (needs_pan or needs_aadhaar) else "",
    }


def validate_pan_format(raw_pan: str) -> str:
    """Validate PAN format ^[A-Z]{5}[0-9]{4}[A-Z]$ and return normalized uppercase PAN."""
    pan = re.sub(r"\s+", "", str(raw_pan or "")).upper()
    if not PAN_REGEX.match(pan):
        raise ValueError("Invalid PAN format. Expected 10 characters like ABCDE1234F.")
    return pan


def mask_pan(pan: str) -> str:
    """Mask PAN as ABCDE****F."""
    return f"{pan[:5]}****{pan[-1]}"


def encrypt_pan(pan: str, fernet_key: bytes) -> str:
    """Encrypt validated PAN using Fernet symmetric encryption."""
    return Fernet(fernet_key).encrypt(pan.encode("utf-8")).decode("utf-8")


def decrypt_pan(token: str, fernet_key: bytes) -> str:
    """Decrypt encrypted PAN token using Fernet."""
    return Fernet(fernet_key).decrypt(token.encode("utf-8")).decode("utf-8")


def validate_aadhaar_and_extract_last4(raw_aadhaar: str) -> tuple[str, str]:
    """
    Validate 12-digit Aadhaar format and Verhoeff checksum in memory.
    Immediately discards the full number and returns ONLY (masked_display, last4).
    """
    digits = re.sub(r"[\s-]+", "", str(raw_aadhaar or "").strip())
    if len(digits) != 12 or not digits.isdigit():
        raise ValueError("Invalid Aadhaar format. Must be exactly 12 digits.")
    if not verhoeff_validate(digits):
        raise ValueError("Invalid Aadhaar number (failed Verhoeff checksum).")
    last4 = digits[-4:]
    masked = f"XXXX XXXX {last4}"
    del digits
    return masked, last4


def check_id_card_name_mismatch(
    profile_name: str,
    card_name: str,
    doc_type: str,
) -> dict[str, Any] | None:
    """
    Compare name typed from PAN or Aadhaar card with profile name using existing fuzzy logic.
    Returns discrepancy dict with office guidance on mismatch, or None if clean match.
    """
    prof = str(profile_name or "").strip()
    card = str(card_name or "").strip()
    if not prof or not card:
        return None

    sim = fuzzy_name_similarity(prof, card)
    if sim >= 98.0:
        return None

    dt = doc_type.strip().lower()
    doc_label = DOC_LABELS.get(dt, {}).get("en", dt.upper())
    guidance = get_office_for_issue(doc_type=dt, issue_code="NAME_MISMATCH")
    severity = "critical" if sim < 75.0 else "warning"
    code = f"{dt.upper()}_NAME_MISMATCH"
    return {
        "severity": severity,
        "code": code,
        "field": "name",
        "title": f"Name mismatch on {doc_label} ({sim}% match)",
        "detail": f"Profile has '{prof}', whereas {doc_label} card name shows '{card}'.",
        "docs_involved": [dt],
        "similarity_score": sim,
        "contact": guidance["office"],
        "office": guidance["office"],
        "office_kn": guidance["office_kn"],
        "helpline": guidance["helpline"],
    }


def generate_demo_otp_code() -> str:
    """Generate a random 6-digit OTP for DEMO_MODE simulation."""
    return f"{secrets.randbelow(900000) + 100000}"


def hash_otp(otp: str, salt: str | None = None) -> tuple[str, str]:
    """Hash a 6-digit OTP with a random salt via PBKDF2-HMAC-SHA256. Never stores plaintext."""
    chosen_salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        otp.strip().encode("utf-8"),
        chosen_salt.encode("utf-8"),
        100_000,
    ).hex()
    return chosen_salt, digest


def verify_otp_hash(otp: str, salt: str, expected_hash: str) -> bool:
    """Verify an entered OTP against the stored salted hash in constant time."""
    if not otp or not salt or not expected_hash:
        return False
    _, actual_hash = hash_otp(otp, salt=salt)
    return hmac.compare_digest(actual_hash, expected_hash)
