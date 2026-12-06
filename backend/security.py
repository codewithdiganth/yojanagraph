"""
Security, privacy, and input-sanitization helpers for YojanaGraph.

Enforces:
- Never storing Aadhaar numbers, plaintext passwords, OTPs, or bank account numbers.
- Safe local-only redirect URLs (preventing open redirects).
- Salted password hashing via Werkzeug.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from werkzeug.security import check_password_hash, generate_password_hash


class SensitiveDataError(ValueError):
    """Raised when forbidden sensitive PII (Aadhaar number, OTP, bank acct, raw password) is submitted."""


FORBIDDEN_SECRET_KEYS: frozenset[str] = frozenset({
    "aadhaar_number",
    "aadhaar_no",
    "aadhar_number",
    "aadhar_no",
    "uid_number",
    "uidai_number",
    "password",
    "passwd",
    "raw_password",
    "otp",
    "otp_code",
    "bank_account",
    "bank_account_number",
    "account_number",
    "acct_no",
    "acc_no",
})

ALLOWED_PROFILE_KEYS: tuple[str, ...] = (
    "full_name",
    "father_name",
    "age",
    "annual_income",
    "gender",
    "role",
    "area_type",
    "category",
)

ALLOWED_DOCUMENT_KEYS: tuple[str, ...] = (
    "doc_type",
    "filename",
    "name",
    "father_name",
    "dob",
    "annual_income",
    "issue_date",
    "valid_until",
    "category",
    "address",
    "bank_last4",
    "ifsc",
    "masked_id",
    "encrypted_pan",
    "extraction_mode",
    "ocr_confidences",
    "confirmed",
)

# Matches 12-digit Aadhaar-like numbers (with optional spaces or hyphens)
_AADHAAR_PATTERN = re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}\b")
# Matches 9-18 digit bank account-like strings when standalone
_BANK_ACCT_PATTERN = re.compile(r"\b\d{9,18}\b")


def hash_password(password: str) -> str:
    """Hash a password using Werkzeug's salted PBKDF2/scrypt hashing."""
    return generate_password_hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    """Verify a plaintext password against a stored salted hash."""
    if not password_hash or not password:
        return False
    return check_password_hash(password_hash, password)


def scrub_sensitive_text(text: str) -> str:
    """Redact any 12-digit Aadhaar-like or long account numbers from free-text strings."""
    if not text:
        return ""
    scrubbed = _AADHAAR_PATTERN.sub("[REDACTED-ID]", str(text))
    scrubbed = _BANK_ACCT_PATTERN.sub("[REDACTED-NUM]", scrubbed)
    return scrubbed


def _check_forbidden_keys(obj: Any, path: str = "") -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            key_norm = str(k).strip().lower()
            if key_norm in FORBIDDEN_SECRET_KEYS and v not in (None, "", []):
                raise SensitiveDataError(
                    f"Forbidden sensitive field '{k}' cannot be stored by YojanaGraph."
                )
            if isinstance(v, (dict, list)):
                _check_forbidden_keys(v, f"{path}.{k}" if path else str(k))
            elif isinstance(v, str) and _AADHAAR_PATTERN.search(v):
                raise SensitiveDataError(
                    "12-digit Aadhaar-like numbers must not be stored."
                )
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _check_forbidden_keys(item, f"{path}[{idx}]")


def sanitize_profile_for_storage(profile: dict[str, Any]) -> dict[str, Any]:
    """Validate and extract only non-sensitive allowlisted citizen profile fields."""
    if not isinstance(profile, dict):
        raise SensitiveDataError("Profile must be a JSON object.")
    _check_forbidden_keys(profile)

    return {
        "full_name": scrub_sensitive_text(str(profile.get("full_name", "")).strip()) or "Citizen",
        "father_name": scrub_sensitive_text(str(profile.get("father_name", "")).strip()),
        "age": int(profile.get("age", 20)),
        "annual_income": float(profile.get("annual_income", 0)),
        "gender": str(profile.get("gender", "All")).strip() or "All",
        "role": str(profile.get("role", "student")).strip() or "student",
        "area_type": str(profile.get("area_type", "Rural")).strip() or "Rural",
        "category": scrub_sensitive_text(str(profile.get("category", "")).strip()),
    }


def sanitize_documents_for_storage(documents: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Validate and extract ONLY document metadata (types, names, dates, income)
    for storage — never raw document bytes, Aadhaar numbers, OTPs, or bank accounts.
    """
    if not isinstance(documents, list):
        raise SensitiveDataError("Documents must be a list.")
    _check_forbidden_keys(documents)

    sanitized: list[dict[str, Any]] = []
    for doc in documents:
        if not isinstance(doc, dict):
            continue
        income_val = doc.get("annual_income")
        if income_val in ("", None):
            parsed_income = None
        else:
            parsed_income = float(income_val)
        bank_last4 = str(doc.get("bank_last4", "")).strip()
        if bank_last4 and (len(bank_last4) != 4 or not bank_last4.isdigit()):
            raise SensitiveDataError("Only the last 4 digits of bank account number may be stored.")
        sanitized.append({
            "doc_type": str(doc.get("doc_type", "unknown")).strip().lower() or "unknown",
            "filename": scrub_sensitive_text(str(doc.get("filename", "")).strip()),
            "name": scrub_sensitive_text(str(doc.get("name", "")).strip()),
            "father_name": scrub_sensitive_text(str(doc.get("father_name", "")).strip()),
            "dob": str(doc.get("dob", "")).strip(),
            "annual_income": parsed_income,
            "issue_date": str(doc.get("issue_date", "")).strip(),
            "valid_until": str(doc.get("valid_until", "")).strip(),
            "category": scrub_sensitive_text(str(doc.get("category", "")).strip()),
            "address": scrub_sensitive_text(str(doc.get("address", "")).strip()),
            "bank_last4": bank_last4,
            "ifsc": scrub_sensitive_text(str(doc.get("ifsc", "")).strip().upper()),
            "masked_id": str(doc.get("masked_id", "")).strip(),
            "encrypted_pan": str(doc.get("encrypted_pan", "")).strip(),
            "extraction_mode": str(doc.get("extraction_mode", "in_memory")).strip() or "in_memory",
            "ocr_confidences": doc.get("ocr_confidences") if isinstance(doc.get("ocr_confidences"), dict) else {},
            "confirmed": bool(doc.get("confirmed", True)),
        })
    return sanitized


def is_safe_local_redirect(target: str | None) -> bool:
    """Return True only if target is a relative local path (prevents open redirects)."""
    if not target:
        return False
    stripped = target.strip()
    if not stripped.startswith("/") or stripped.startswith("//") or stripped.startswith("/\\"):
        return False
    parsed = urlparse(stripped)
    return parsed.scheme == "" and parsed.netloc == ""
