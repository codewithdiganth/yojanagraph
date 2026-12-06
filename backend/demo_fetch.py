"""
Simulated Demo Fetch helper (DEMO_MODE=true ONLY).

Reads fake test records from demo_identities.json, validates input, and
immediately discards the full 12-digit number while retaining ONLY the last
4 digits (XXXX XXXX 1234). Never calls any real UIDAI, NSDL, or DigiLocker API.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any


DEFAULT_DEMO_IDENTITIES_PATH = Path(__file__).resolve().parent.parent / "demo_identities.json"

SIMULATED_FETCH_BANNER = (
    "SIMULATED FETCH — DEMO DATA ONLY. "
    "A real version would use DigiLocker or Aadhaar eKYC with the citizen's own consent and OTP."
)
DEMO_FETCH_DISABLED_MSG = (
    "Automatic data fetch is not available in this version. Please enter or upload your details."
)
DEMO_RECORD_NOT_FOUND_MSG = "No demo record found — please enter your details manually."


def load_demo_identities(path: Path | str | None = None) -> list[dict[str, Any]]:
    target = Path(path) if path else DEFAULT_DEMO_IDENTITIES_PATH
    if not target.exists():
        return []
    with target.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return list(data.get("identities", []))


def lookup_demo_identity_and_discard(
    raw_number: str,
    path: Path | str | None = None,
) -> tuple[dict[str, Any] | None, str, str]:
    """
    Look up a 12-digit number in demo_identities.json and immediately discard the
    full number from memory. Returns (safe_identity_or_None, masked_aadhaar, last4).
    """
    digits = re.sub(r"[\s-]+", "", str(raw_number or "").strip())
    if len(digits) != 12 or not digits.isdigit():
        del digits
        raise ValueError("Please enter a 12-digit number for simulated demo lookup.")

    last4 = digits[-4:]
    masked = f"XXXX XXXX {last4}"
    matched: dict[str, Any] | None = None

    for item in load_demo_identities(path):
        candidate = re.sub(r"[\s-]+", "", str(item.get("demo_aadhaar_number", "")).strip())
        if candidate == digits:
            matched = {
                "name": str(item.get("name", "")).strip(),
                "father_name": str(item.get("father_name", "")).strip(),
                "dob": str(item.get("dob", "")).strip(),
                "address": str(item.get("address", "")).strip(),
                "aadhaar_masked": masked,
                "last4": last4,
            }
            break

    del digits
    return matched, masked, last4
