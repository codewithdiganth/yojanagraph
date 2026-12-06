"""
Office Guidance mapping for YojanaGraph document discrepancies.

Maps document types and issue categories to the exact Karnataka / Central
government office and verified helpline where a citizen should fix a mismatch
or renew an expired certificate.
"""

from __future__ import annotations

from typing import Any


OFFICE_GUIDANCE_BY_DOC_TYPE: dict[str, dict[str, str]] = {
    "aadhaar": {
        "office": "UIDAI myAadhaar portal or Aadhaar Seva Kendra / Nearest Grama One",
        "office_kn": "UIDAI myAadhaar ಪೋರ್ಟಲ್ ಅಥವಾ ಆಧಾರ್ ಸೇವಾ ಕೇಂದ್ರ / ಗ್ರಾಮ ಒನ್",
        "helpline": "1947 (UIDAI Toll-Free) · 1902 (Karnataka Citizen Helpline)",
        "helpline_kn": "1947 (ಆಧಾರ್ ಉಚಿತ ಸಹಾಯವಾಣಿ) · 1902 (ಕರ್ನಾಟಕ ನಾಗರಿಕ ಸಹಾಯವಾಣಿ)",
    },
    "pan": {
        "office": "NSDL or UTIITSL PAN services",
        "office_kn": "NSDL ಅಥವಾ UTIITSL PAN ಸೇವೆಗಳು",
        "helpline": "1800-180-1961 (Income Tax / PAN Helpline)",
        "helpline_kn": "1800-180-1961 (ಆದಾಯ ತೆರಿಗೆ / PAN ಸಹಾಯವಾಣಿ)",
    },
    "income_certificate": {
        "office": "Tahsildar / Revenue Inspector at Nadakacheri (Atalji Janasnehi Kendra) or Grama One",
        "office_kn": "ತಹಶೀಲ್ದಾರ್ / ನಾಡಕಚೇರಿ (ಅಟಲ್‌ಜಿ ಜನಸ್ನೇಹಿ ಕೇಂದ್ರ) ಅಥವಾ ಗ್ರಾಮ ಒನ್",
        "helpline": "1902 (Karnataka Janaspandana) · 155300 (Citizen Call Center)",
        "helpline_kn": "1902 (ಜನಸ್ಪಂದನ ಸಹಾಯವಾಣಿ) · 155300 (ನಾಗರಿಕ ಸೇವಾ ಕೇಂದ್ರ)",
    },
    "caste_certificate": {
        "office": "Tahsildar / Revenue Inspector at Nadakacheri (Atalji Janasnehi Kendra) or Grama One",
        "office_kn": "ತಹಶೀಲ್ದಾರ್ / ನಾಡಕಚೇರಿ (ಅಟಲ್‌ಜಿ ಜನಸ್ನೇಹಿ ಕೇಂದ್ರ) ಅಥವಾ ಗ್ರಾಮ ಒನ್",
        "helpline": "1902 (Karnataka Janaspandana) · 155300 (Citizen Call Center)",
        "helpline_kn": "1902 (ಜನಸ್ಪಂದನ ಸಹಾಯವಾಣಿ) · 155300 (ನಾಗರಿಕ ಸೇವಾ ಕೇಂದ್ರ)",
    },
    "residence_certificate": {
        "office": "Tahsildar / Revenue Inspector at Nadakacheri (Atalji Janasnehi Kendra) or Grama One",
        "office_kn": "ತಹಶೀಲ್ದಾರ್ / ನಾಡಕಚೇರಿ (ಅಟಲ್‌ಜಿ ಜನಸ್ನೇಹಿ ಕೇಂದ್ರ) ಅಥವಾ ಗ್ರಾಮ ಒನ್",
        "helpline": "1902 (Karnataka Janaspandana) · 155300 (Citizen Call Center)",
        "helpline_kn": "1902 (ಜನಸ್ಪಂದನ ಸಹಾಯವಾಣಿ) · 155300 (ನಾಗರಿಕ ಸೇವಾ ಕೇಂದ್ರ)",
    },
    "age_proof": {
        "office": "Tahsildar / Municipal Birth & Death Registrar / School Head",
        "office_kn": "ತಹಶೀಲ್ದಾರ್ / ನಗರಸಭೆ ಜನನ-ಮರಣ ನೋಂದಣಿ ಕಚೇರಿ / ಶಾಲಾ ಮುಖ್ಯಸ್ಥರು",
        "helpline": "1902 (Karnataka Janaspandana) · 155300 (Citizen Call Center)",
        "helpline_kn": "1902 (ಜನಸ್ಪಂದನ ಸಹಾಯವಾಣಿ) · 155300 (ನಾಗರಿಕ ಸೇವಾ ಕೇಂದ್ರ)",
    },
    "marks_card": {
        "office": "School Principal / College Scholarship Nodal Officer / University Registrar",
        "office_kn": "ಶಾಲಾ/ಕಾಲೇಜು ಪ್ರಾಂಶುಪಾಲರು / ವಿದ್ಯಾರ್ಥಿವೇತನ ನೋಡಲ್ ಅಧಿಕಾರಿ",
        "helpline": "1902 (Karnataka Helpline) · 1947 (UIDAI Aadhaar)",
        "helpline_kn": "1902 (ಕರ್ನಾಟಕ ಸಹಾಯವಾಣಿ) · 1947 (ಆಧಾರ್ ಸಹಾಯವಾಣಿ)",
    },
    "ration_card": {
        "office": "Food & Civil Supplies Inspector / Grama One / Bangalore One",
        "office_kn": "ಆಹಾರ ಮತ್ತು ನಾಗರಿಕ ಸರಬರಾಜು ಇಲಾಖೆ / ಗ್ರಾಮ ಒನ್",
        "helpline": "1967 (Ahara Toll-Free) · 1902 (Karnataka Helpline)",
        "helpline_kn": "1967 (ಆಹಾರ ಸಹಾಯವಾಣಿ) · 1902 (ಕರ್ನಾಟಕ ಸಹಾಯವಾಣಿ)",
    },
    "labour_card": {
        "office": "Karnataka Labour Dept / KBOCWWB Facilitation Officer",
        "office_kn": "ಕರ್ನಾಟಕ ಕಾರ್ಮಿಕ ಇಲಾಖೆ / KBOCWWB ಕಚೇರಿ",
        "helpline": "155214 (Labour Helpline) · 1902 (Karnataka Helpline)",
        "helpline_kn": "155214 (ಕಾರ್ಮಿಕ ಸಹಾಯವಾಣಿ) · 1902 (ಕರ್ನಾಟಕ ಸಹಾಯವಾಣಿ)",
    },
    "bank_passbook": {
        "office": "Home Bank Branch Manager / NPCI-DBT Seeding Counter",
        "office_kn": "ಬ್ಯಾಂಕ್ ಶಾಖಾ ವ್ಯವಸ್ಥಾಪಕರು / NPCI-DBT ಕೌಂಟರ್",
        "helpline": "1902 (Karnataka DBT Desk) · Bank Toll-Free on Passbook",
        "helpline_kn": "1902 (ಕರ್ನಾಟಕ DBT ವಿಭಾಗ) · ಬ್ಯಾಂಕ್ ಪಾಸ್‌ಬುಕ್ ಸಹಾಯವಾಣಿ",
    },
    "default": {
        "office": "Nearest Grama One / Karnataka One / Seva Sindhu Facilitation Center",
        "office_kn": "ಹತ್ತಿರದ ಗ್ರಾಮ ಒನ್ / ಕರ್ನಾಟಕ ಒನ್ / ಸೇವಾ ಸಿಂಧು ಕೇಂದ್ರ",
        "helpline": "1902 (Karnataka Citizen Helpline) · 14555 (AB-ArK Health)",
        "helpline_kn": "1902 (ಕರ್ನಾಟಕ ನಾಗರಿಕ ಸಹಾಯವಾಣಿ) · 14555 (ಆರೋಗ್ಯ ಸಹಾಯವಾಣಿ)",
    },
}


def get_office_for_issue(
    doc_type: str = "",
    issue_code: str = "",
    issue_kind: str = "",
) -> dict[str, str]:
    """Return the exact office and helpline guidance for a document or issue code."""
    dt = (doc_type or "").strip().lower()
    code = (issue_code or "").strip().upper()
    kind = (issue_kind or "").strip().lower()

    if code == "DOB_CONFLICT_ACROSS_DOCS":
        return {
            "office": "UIDAI Aadhaar Seva Kendra / School Principal / Tahsildar Office",
            "office_kn": "ಆಧಾರ್ ಸೇವಾ ಕೇಂದ್ರ / ಶಾಲಾ ಪ್ರಾಂಶುಪಾಲರು / ತಹಶೀಲ್ದಾರ್ ಕಚೇರಿ",
            "helpline": "1947 (UIDAI) · 1902 (Karnataka Citizen Helpline)",
            "helpline_kn": "1947 (ಆಧಾರ್) · 1902 (ಕರ್ನಾಟಕ ನಾಗರಿಕ ಸಹಾಯವಾಣಿ)",
        }

    if code == "MISSING_REQUIRED_DOCS":
        if dt in OFFICE_GUIDANCE_BY_DOC_TYPE:
            return dict(OFFICE_GUIDANCE_BY_DOC_TYPE[dt])
        return {
            "office": "Nadakacheri / Grama One / Karnataka One Center",
            "office_kn": "ನಾಡಕಚೇರಿ / ಗ್ರಾಮ ಒನ್ / ಕರ್ನಾಟಕ ಒನ್ ಕೇಂದ್ರ",
            "helpline": "1902 (Karnataka Helpline) · 1947 (Aadhaar)",
            "helpline_kn": "1902 (ಕರ್ನಾಟಕ ಸಹಾಯವಾಣಿ) · 1947 (ಆಧಾರ್)",
        }

    if dt in OFFICE_GUIDANCE_BY_DOC_TYPE:
        return dict(OFFICE_GUIDANCE_BY_DOC_TYPE[dt])

    if kind in ("expiry", "income", "missing"):
        return dict(OFFICE_GUIDANCE_BY_DOC_TYPE["income_certificate"])

    return dict(OFFICE_GUIDANCE_BY_DOC_TYPE["default"])


def enrich_discrepancies_with_office_guidance(
    discrepancies: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Attach explicit `office` guidance from `office_guidance.py` to every discrepancy."""
    enriched: list[dict[str, Any]] = []
    for item in discrepancies or []:
        copy_item = dict(item)
        docs_involved = copy_item.get("docs_involved") or []
        primary_doc = str(docs_involved[0]) if len(docs_involved) == 1 else ""
        code = str(copy_item.get("code", ""))
        guidance = get_office_for_issue(doc_type=primary_doc, issue_code=code)

        # Preserve any more specific contact if already matched on multiple docs,
        # otherwise use the authoritative office_guidance mapping.
        office = guidance["office"]
        if not primary_doc and copy_item.get("contact") and code != "DOB_CONFLICT_ACROSS_DOCS":
            office = str(copy_item["contact"])

        copy_item["office"] = office
        copy_item["office_kn"] = copy_item.get("contact_kn") or guidance["office_kn"]
        copy_item["helpline"] = copy_item.get("helpline") or guidance["helpline"]
        copy_item["helpline_kn"] = copy_item.get("helpline_kn") or guidance["helpline_kn"]
        enriched.append(copy_item)
    return enriched
