"""
Portal Required-Field Checklist & Portal-Ready Data Pack builder.

Builds the field list from the scheme's verified `required_docs` and
`required_fields` DB column. Never invents required fields when
`required_fields` is empty.
"""

from __future__ import annotations

from typing import Any


FIELD_DISPLAY_LABELS: dict[str, str] = {
    "full_name": "Full Name",
    "name": "Applicant Name",
    "father_name": "Father's / Guardian's Name",
    "dob": "Date of Birth",
    "age": "Age (Years)",
    "annual_income": "Annual Income (INR)",
    "income_amount": "Certified Income Amount (INR)",
    "gender": "Gender",
    "role": "Applicant Role",
    "area_type": "Area Type",
    "category": "Category / Caste Category",
    "issue_date": "Certificate Issue Date",
    "expiry_date": "Certificate Expiry / Valid Until Date",
    "valid_until": "Certificate Valid Until Date",
    "certificate_type": "Certificate Type",
}


def _resolve_field_value_and_confidence(
    field_key: str,
    field_values: dict[str, Any],
    documents: list[dict[str, Any]],
) -> tuple[str, float | None, str]:
    """
    Resolve a portal field's value and OCR confidence from confirmed profile & documents.
    Supports either plain field keys ('full_name', 'dob', 'category') or
    doc-prefixed keys ('income_certificate.annual_income').
    """
    fk = field_key.strip()
    if "." in fk:
        doc_scope, sub_field = fk.split(".", 1)
        scoped_docs = [d for d in documents if str(d.get("doc_type", "")).lower() == doc_scope.lower()]
        val, conf, mapped = _lookup_in_docs(sub_field, scoped_docs)
        return val, conf, mapped

    norm = fk.lower()
    alias_to_profile = {
        "full_name": "full_name",
        "name": "full_name",
        "applicant_name": "full_name",
        "father_name": "father_name",
        "age": "age",
        "annual_income": "annual_income",
        "income_amount": "annual_income",
        "gender": "gender",
        "role": "role",
        "area_type": "area_type",
        "category": "category",
    }
    alias_to_doc = {
        "full_name": "name",
        "name": "name",
        "applicant_name": "name",
        "father_name": "father_name",
        "dob": "dob",
        "date_of_birth": "dob",
        "annual_income": "annual_income",
        "income_amount": "annual_income",
        "issue_date": "issue_date",
        "expiry_date": "valid_until",
        "valid_until": "valid_until",
        "certificate_type": "doc_type",
        "category": "category",
    }

    doc_key = alias_to_doc.get(norm, norm)
    doc_val, doc_conf, mapped_field = _lookup_in_docs(doc_key, documents)
    if doc_val:
        return doc_val, doc_conf, mapped_field

    prof_key = alias_to_profile.get(norm)
    if prof_key and field_values.get(prof_key) not in (None, ""):
        return str(field_values[prof_key]), None, prof_key

    return "", None, mapped_field or norm


def _lookup_in_docs(doc_field: str, docs: list[dict[str, Any]]) -> tuple[str, float | None, str]:
    norm = doc_field.lower()
    if norm in ("income_amount", "annual_income"):
        norm = "annual_income"
    elif norm in ("expiry_date", "valid_until"):
        norm = "valid_until"
    elif norm == "certificate_type":
        norm = "doc_type"
    elif norm in ("full_name", "applicant_name"):
        norm = "name"

    conf_key = {
        "name": "name",
        "father_name": "father_name",
        "dob": "dob",
        "annual_income": "income_amount",
        "issue_date": "issue_date",
        "valid_until": "expiry_date",
        "doc_type": "certificate_type",
        "category": "category",
    }.get(norm, norm)

    for d in docs:
        raw = d.get(norm)
        if raw not in (None, ""):
            confs = d.get("ocr_confidences") or {}
            c_info = confs.get(conf_key)
            c_val = None
            if isinstance(c_info, dict) and c_info.get("confidence") is not None:
                c_val = float(c_info["confidence"])
            elif isinstance(c_info, (int, float)):
                c_val = float(c_info)
            return str(raw), c_val, norm
    return "", None, norm


def build_portal_required_fields_checklist(
    scheme: dict[str, Any],
    field_values: dict[str, Any],
    documents: list[dict[str, Any]],
    check_results: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Build the required-field checklist and portal-ready data pack from the scheme's
    verified `required_docs` and `required_fields`.

    Returns:
      - verified: bool (False when scheme.required_fields is empty)
      - message: fallback notice if unverified
      - required_docs: list of required document types
      - items: list of checklist items with status in {'found', 'missing', 'needs_checking'}
      - pack_fields: list of {'field_name', 'label', 'value'} for portal-ready copy table
    """
    req_fields = [str(f).strip() for f in (scheme.get("required_fields") or []) if str(f).strip()]
    req_docs = [str(d).strip() for d in (scheme.get("required_docs") or []) if str(d).strip()]
    discrepancies = (check_results or {}).get("discrepancies") or []
    mismatch_fields = {str(d.get("field", "")).lower() for d in discrepancies if d.get("field")}

    if not req_fields:
        return {
            "verified": False,
            "message": "Portal data requirements not yet verified for this scheme. Check the official portal.",
            "required_docs": req_docs,
            "items": [],
            "pack_fields": [],
        }

    items: list[dict[str, Any]] = []
    pack_fields: list[dict[str, Any]] = []

    for fk in req_fields:
        val, conf, mapped_key = _resolve_field_value_and_confidence(fk, field_values, documents)
        label = FIELD_DISPLAY_LABELS.get(fk, fk.replace("_", " ").replace(".", " — ").title())

        if not val:
            status = "missing"
            reason = "upload or enter this"
        else:
            has_mismatch = (
                fk.lower() in mismatch_fields
                or mapped_key.lower() in mismatch_fields
                or (mapped_key == "annual_income" and "annual_income" in mismatch_fields)
                or (mapped_key == "valid_until" and "valid_until" in mismatch_fields)
                or (mapped_key == "name" and "name" in mismatch_fields)
            )
            low_conf = conf is not None and conf < 65.0
            if has_mismatch or low_conf:
                status = "needs_checking"
                if low_conf and has_mismatch:
                    reason = f"Low OCR confidence ({conf}%) & profile mismatch"
                elif low_conf:
                    reason = f"Low OCR confidence ({conf}%)"
                else:
                    reason = "Mismatch with profile or expired/invalid value"
            else:
                status = "found"
                reason = "Confirmed"

        items.append({
            "field_name": fk,
            "label": label,
            "value": val,
            "status": status,
            "reason": reason,
            "confidence": conf,
        })
        pack_fields.append({
            "field_name": fk,
            "label": label,
            "value": val or "-",
        })

    return {
        "verified": True,
        "message": "",
        "required_docs": req_docs,
        "items": items,
        "pack_fields": pack_fields,
    }
